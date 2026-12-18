"""Signature-based safe file inspection and bounded ZIP archive extraction."""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import math
import os
import posixpath
import stat
import struct
import wave
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from research_core.storage.base import StorageSecurityError

SUPPORTED_FORMATS = frozenset({
    "csv", "tsv", "json", "jsonl", "txt", "parquet", "wav",
    "png", "jpeg", "gif", "bmp", "webp", "zip",
})

MAX_ZIP_FILES = 500
MAX_ZIP_UNCOMPRESSED_BYTES = 200 * 1024 * 1024  # 200 MB safety ceiling
MAX_ZIP_COMPRESSION_RATIO = 50.0


def parquet_dependency_available() -> bool:
    return bool(
        importlib.util.find_spec("pyarrow") is not None
        or importlib.util.find_spec("fastparquet") is not None
    )


def detect_signature(content: bytes, filename: str = "") -> str:
    """Identify dataset file format from magic signatures and safe structural cues."""
    if not content:
        ext = Path(filename).suffix.lower()
        return {
            ".csv": "csv", ".tsv": "tsv", ".json": "json", ".jsonl": "jsonl",
            ".txt": "txt", ".parquet": "parquet", ".wav": "wav",
        }.get(ext, "unknown")

    head = content[:32]
    if head.startswith(b"PK\x03\x04") or head.startswith(b"PK\x05\x06"):
        return "zip"
    if len(content) >= 12 and head[:4] == b"RIFF" and content[8:12] == b"WAVE":
        return "wav"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head.startswith(b"BM"):
        return "bmp"
    if len(content) >= 12 and head[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "webp"
    if head.startswith(b"PAR1") or (len(content) >= 8 and content[:4] == b"PAR1" and content[-4:] == b"PAR1"):
        return "parquet"

    # Reject obvious non-supported binary headers (PDF/ELF/PE/MZ) cleanly instead of misreading as TXT
    if head.startswith((b"%PDF-", b"\x7fELF", b"MZ", b"\x1f\x8b\x08")):
        return "unsupported_binary"

    # Text-based formats: verify decodable UTF-8 and inspect structure cleanly
    sample = content[:65536]
    if b"\x00" in sample:
        return "unsupported_binary"
    try:
        text = sample.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = sample.decode("latin-1")
        except UnicodeDecodeError:
            return "unsupported_binary"

    stripped = text.lstrip()
    ext = Path(filename).suffix.lower()

    if stripped.startswith(("{", "[")):
        lines = [line.strip() for line in stripped.splitlines() if line.strip()]
        if ext == ".jsonl":
            return "jsonl"
        if len(lines) > 1 and all(line.startswith("{") and line.endswith("}") for line in lines[:5]):
            try:
                for line in lines[:5]:
                    json.loads(line)
                return "jsonl"
            except ValueError:
                pass
        return "json"

    first_lines = [line for line in text.splitlines()[:5] if line.strip()]
    if ext == ".tsv" or (first_lines and "\t" in first_lines[0] and "," not in first_lines[0]):
        return "tsv"
    if ext == ".csv":
        return "csv"
    if first_lines and "," in first_lines[0] and len(first_lines) >= 2:
        try:
            reader = list(csv.reader(io.StringIO("\n".join(first_lines[:4]))))
            if len(reader) >= 2 and len(reader[0]) >= 2 and len(reader[0]) == len(reader[1]):
                return "csv"
        except csv.Error:
            pass
    if ext == ".txt":
        return "txt"
    if first_lines:
        return "txt"
    return "unknown"


def _inspect_png(content: bytes) -> dict[str, Any]:
    if len(content) < 24 or content[:8] != b"\x89PNG\r\n\x1a\n":
        return {"corrupted": True, "error": "Invalid or truncated PNG header."}
    length, chunk_type = struct.unpack(">I4s", content[8:16])
    if chunk_type != b"IHDR" or length < 13 or len(content) < 29:
        return {"corrupted": True, "error": "Missing or invalid PNG IHDR chunk."}
    width, height, _bit_depth, color_type = struct.unpack(">IIBB", content[16:26])
    if width <= 0 or height <= 0:
        return {"corrupted": True, "error": "PNG image has non-positive dimensions."}
    if b"IEND" not in content[-16:]:
        return {"corrupted": True, "error": "Truncated PNG missing IEND trailer."}
    mode_map = {0: "L", 2: "RGB", 3: "P", 4: "LA", 6: "RGBA"}
    return {
        "corrupted": False,
        "width": int(width),
        "height": int(height),
        "color_mode": mode_map.get(color_type, f"PNG_TYPE_{color_type}"),
    }


def _inspect_jpeg(content: bytes) -> dict[str, Any]:
    if len(content) < 4 or content[:2] != b"\xff\xd8":
        return {"corrupted": True, "error": "Invalid JPEG header."}
    if b"\xff\xd9" not in content[-16:]:
        return {"corrupted": True, "error": "Truncated JPEG missing EOI marker."}
    idx = 2
    size = len(content)
    sof_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while idx + 4 < size:
        if content[idx] != 0xFF:
            idx += 1
            continue
        while idx < size and content[idx] == 0xFF:
            idx += 1
        if idx >= size:
            break
        marker = content[idx]
        idx += 1
        if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7):
            continue
        if idx + 2 > size:
            break
        seg_len = struct.unpack(">H", content[idx:idx + 2])[0]
        if seg_len < 2 or idx + seg_len > size:
            return {"corrupted": True, "error": "Malformed JPEG segment length."}
        if marker in sof_markers and seg_len >= 8:
            height, width, components = struct.unpack(">HHB", content[idx + 3:idx + 8])
            mode = {1: "L", 3: "RGB", 4: "CMYK"}.get(components, f"CH_{components}")
            return {"corrupted": False, "width": int(width), "height": int(height), "color_mode": mode}
        idx += seg_len
    return {"corrupted": True, "error": "Could not locate JPEG frame header."}


def _inspect_gif(content: bytes) -> dict[str, Any]:
    if len(content) < 10 or not content.startswith((b"GIF87a", b"GIF89a")):
        return {"corrupted": True, "error": "Truncated or invalid GIF header."}
    width, height = struct.unpack("<HH", content[6:10])
    if width <= 0 or height <= 0:
        return {"corrupted": True, "error": "GIF has invalid dimensions."}
    return {"corrupted": False, "width": int(width), "height": int(height), "color_mode": "P"}


def _inspect_bmp(content: bytes) -> dict[str, Any]:
    if len(content) < 30 or not content.startswith(b"BM"):
        return {"corrupted": True, "error": "Truncated or invalid BMP header."}
    width, height = struct.unpack("<ii", content[18:26])
    bpp = struct.unpack("<H", content[28:30])[0]
    mode = "RGBA" if bpp == 32 else ("RGB" if bpp == 24 else ("L" if bpp == 8 else f"{bpp}bpp"))
    if width <= 0 or height == 0:
        return {"corrupted": True, "error": "BMP has invalid dimensions."}
    return {"corrupted": False, "width": int(width), "height": abs(int(height)), "color_mode": mode}


def _inspect_webp(content: bytes) -> dict[str, Any]:
    if len(content) < 30 or content[:4] != b"RIFF" or content[8:12] != b"WEBP":
        return {"corrupted": True, "error": "Truncated or invalid WebP header."}
    chunk = content[12:16]
    if chunk == b"VP8X" and len(content) >= 30:
        w = int.from_bytes(content[24:27], "little") + 1
        h = int.from_bytes(content[27:30], "little") + 1
        return {"corrupted": False, "width": w, "height": h, "color_mode": "RGBA"}
    if chunk == b"VP8L" and len(content) >= 25:
        bits = int.from_bytes(content[21:25], "little")
        w = (bits & 0x3FFF) + 1
        h = ((bits >> 14) & 0x3FFF) + 1
        return {"corrupted": False, "width": w, "height": h, "color_mode": "RGBA"}
    if chunk == b"VP8 " and len(content) >= 30 and content[23:26] == b"\x9d\x01\x2a":
        w, h = struct.unpack("<HH", content[26:30])
        return {"corrupted": False, "width": w & 0x3FFF, "height": h & 0x3FFF, "color_mode": "RGB"}
    return {"corrupted": True, "error": "Unsupported or corrupted WebP bitstream."}


def inspect_image_bytes(content: bytes, fmt: str, filename: str = "") -> dict[str, Any]:
    if importlib.util.find_spec("PIL") is not None:
        try:
            from PIL import Image

            with Image.open(io.BytesIO(content)) as img:
                img.verify()
            with Image.open(io.BytesIO(content)) as img2:
                return {
                    "filename": filename,
                    "format": fmt,
                    "corrupted": False,
                    "width": int(img2.width),
                    "height": int(img2.height),
                    "color_mode": str(img2.mode),
                }
        except Exception as exc:  # noqa: BLE001
            return {"filename": filename, "format": fmt, "corrupted": True, "error": str(exc)}

    parser = {
        "png": _inspect_png,
        "jpeg": _inspect_jpeg,
        "gif": _inspect_gif,
        "bmp": _inspect_bmp,
        "webp": _inspect_webp,
    }.get(fmt)
    parsed = parser(content) if parser else {"corrupted": True, "error": f"Unsupported image format: {fmt}"}
    return {"filename": filename, "format": fmt, **parsed}


def inspect_wav_bytes(content: bytes, filename: str = "") -> dict[str, Any]:
    try:
        with wave.open(io.BytesIO(content), "rb") as wf:
            channels = wf.getnchannels()
            sample_rate = wf.getframerate()
            sample_width = wf.getsampwidth()
            frames = wf.getnframes()
            duration = round(frames / float(sample_rate), 4) if sample_rate > 0 else 0.0
            # Verify raw frame readability matches expected payload bounds
            _ = wf.readframes(min(frames, 1024))
            expected_min_bytes = 36 + (frames * channels * sample_width)
            if len(content) < expected_min_bytes:
                return {
                    "filename": filename,
                    "format": "wav",
                    "corrupted": True,
                    "error": "Truncated WAV frame data.",
                }
            return {
                "filename": filename,
                "format": "wav",
                "corrupted": False,
                "sample_rate": int(sample_rate),
                "channels": int(channels),
                "sample_width_bytes": int(sample_width),
                "frame_count": int(frames),
                "duration_seconds": float(duration),
            }
    except (wave.Error, EOFError, struct.error, OSError) as exc:
        return {
            "filename": filename,
            "format": "wav",
            "corrupted": True,
            "error": str(exc),
        }


def inspect_csv_or_tsv(content: bytes, *, delimiter: str) -> dict[str, Any]:
    text = content.decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows_raw = list(reader)
    if not rows_raw:
        return {"columns": [], "records": [], "row_count": 0, "malformed_rows": 0}
    headers = [col.strip() or f"col_{idx}" for idx, col in enumerate(rows_raw[0])]
    records: list[dict[str, Any]] = []
    malformed = 0
    for row in rows_raw[1:]:
        if not row:
            continue
        if len(row) != len(headers):
            malformed += 1
        rec = {
            headers[idx]: (row[idx] if idx < len(row) else "")
            for idx in range(len(headers))
        }
        records.append(rec)
    return {
        "columns": headers,
        "records": records,
        "row_count": len(records),
        "malformed_rows": malformed,
    }


def inspect_json_or_jsonl(content: bytes, *, fmt: str) -> dict[str, Any]:
    text = content.decode("utf-8", errors="replace")
    if fmt == "jsonl":
        records: list[dict[str, Any]] = []
        texts: list[str] = []
        malformed_lines = 0
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
                if isinstance(obj, dict):
                    records.append(obj)
                else:
                    texts.append(str(obj))
            except ValueError:
                malformed_lines += 1
        columns = list(dict.fromkeys(k for rec in records for k in rec.keys()))
        return {
            "records": records,
            "texts": texts,
            "columns": columns,
            "row_count": len(records) + len(texts),
            "malformed_lines": malformed_lines,
        }

    try:
        parsed = json.loads(text)
    except ValueError as exc:
        return {"parse_error": str(exc), "records": [], "columns": [], "row_count": 0}

    if isinstance(parsed, list):
        records = [item for item in parsed if isinstance(item, dict)]
        texts = [str(item) for item in parsed if not isinstance(item, dict)]
        columns = list(dict.fromkeys(k for rec in records for k in rec.keys()))
        return {"records": records, "texts": texts, "columns": columns, "row_count": len(parsed)}
    if isinstance(parsed, dict):
        if isinstance(parsed.get("records"), list):
            records = [r for r in parsed["records"] if isinstance(r, dict)]
            columns = list(dict.fromkeys(k for rec in records for k in rec.keys()))
            return {"records": records, "columns": columns, "row_count": len(records), "top_level_keys": list(parsed.keys())}
        return {"records": [parsed], "columns": list(parsed.keys()), "row_count": 1, "top_level_keys": list(parsed.keys())}
    return {"records": [], "texts": [str(parsed)], "columns": [], "row_count": 1}


def safe_extract_zip_entries(
    content: bytes,
    *,
    extract_dir: Path | None = None,
    max_files: int = MAX_ZIP_FILES,
    max_uncompressed_bytes: int = MAX_ZIP_UNCOMPRESSED_BYTES,
) -> list[dict[str, Any]]:
    """Inspect and optionally extract ZIP archive entries with traversal, symlink, and bomb checks."""
    entries: list[dict[str, Any]] = []
    total_uncompressed = 0
    if extract_dir is not None:
        extract_dir = Path(extract_dir).expanduser().resolve()
        extract_dir.mkdir(parents=True, exist_ok=True)

    try:
        zf = zipfile.ZipFile(io.BytesIO(content), "r")
    except zipfile.BadZipFile as exc:
        raise StorageSecurityError(f"Corrupted or invalid ZIP archive: {exc}") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > max_files:
            raise StorageSecurityError(f"ZIP archive exceeds maximum allowed entry count ({max_files}).")

        for info in infos:
            raw_name = info.filename
            if "\\" in raw_name or "\x00" in raw_name:
                raise StorageSecurityError(f"Unsafe ZIP entry path '{raw_name}'.")
            if raw_name.startswith("/") or PurePosixPath(raw_name).is_absolute() or ":" in raw_name.split("/")[0]:
                raise StorageSecurityError(f"Absolute path forbidden in ZIP archive: '{raw_name}'.")
            normalized = posixpath.normpath(raw_name)
            parts = normalized.split("/")
            if ".." in parts or normalized.startswith(".."):
                raise StorageSecurityError(f"Path traversal forbidden in ZIP archive: '{raw_name}'.")

            # Reject symlinks via POSIX mode bits inside external_attr
            mode = (info.external_attr >> 16) & 0o170000
            if stat.S_ISLNK(mode):
                raise StorageSecurityError(f"Symlink entries are forbidden in ZIP archive: '{raw_name}'.")

            if info.is_dir():
                continue

            if info.file_size > max_uncompressed_bytes:
                raise StorageSecurityError(f"ZIP entry '{raw_name}' exceeds max uncompressed size limit.")
            if info.compress_size > 0 and (info.file_size / float(info.compress_size)) > MAX_ZIP_COMPRESSION_RATIO and info.file_size > 10 * 1024 * 1024:
                raise StorageSecurityError(f"ZIP entry '{raw_name}' triggers compression-ratio bomb protection.")

            total_uncompressed += info.file_size
            if total_uncompressed > max_uncompressed_bytes:
                raise StorageSecurityError("ZIP archive total uncompressed size exceeds safety ceiling.")

            with zf.open(info, "r") as member_stream:
                data = member_stream.read(max_uncompressed_bytes - (total_uncompressed - info.file_size) + 1)
            if len(data) > max_uncompressed_bytes:
                raise StorageSecurityError("ZIP entry expanded past safety limit.")

            if extract_dir is not None:
                dest = (extract_dir / normalized).resolve()
                if not dest.is_relative_to(extract_dir):
                    raise StorageSecurityError(f"ZIP entry escapes extraction root: '{raw_name}'.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)

            entry_fmt = detect_signature(data, raw_name)
            entries.append({
                "filename": normalized,
                "format": entry_fmt,
                "size_bytes": len(data),
                "content": data,
            })
    return entries


def inspect_dataset_payload(
    content: bytes,
    *,
    filename: str,
    max_zip_uncompressed_bytes: int = MAX_ZIP_UNCOMPRESSED_BYTES,
) -> dict[str, Any]:
    """Inspect single-file or ZIP-archived dataset payload cleanly and safely."""
    fmt = detect_signature(content, filename)
    result: dict[str, Any] = {
        "filename": filename,
        "detected_format": fmt,
        "supported": fmt in SUPPORTED_FORMATS,
        "size_bytes": len(content),
        "modality": "unknown",
        "files": [],
        "errors": [],
    }

    if fmt in {"unsupported_binary", "unknown"}:
        result["supported"] = False
        result["errors"].append(f"Unsupported or unrecognized dataset format '{fmt}' for '{filename}'.")
        return result

    if fmt == "zip":
        entries = safe_extract_zip_entries(content, max_uncompressed_bytes=max_zip_uncompressed_bytes)
        sub_files: list[dict[str, Any]] = []
        audio_items: list[dict[str, Any]] = []
        image_items: list[dict[str, Any]] = []
        tabular_records: list[dict[str, Any]] = []
        text_docs: list[dict[str, Any]] = []
        columns: list[str] = []

        for entry in entries:
            efmt = entry["format"]
            edata = entry["content"]
            ename = entry["filename"]
            sub_info: dict[str, Any] = {"filename": ename, "format": efmt, "size_bytes": len(edata)}
            if efmt == "wav":
                wav_info = inspect_wav_bytes(edata, ename)
                sub_info.update(wav_info)
                audio_items.append(wav_info)
            elif efmt in {"png", "jpeg", "gif", "bmp", "webp"}:
                img_info = inspect_image_bytes(edata, efmt, ename)
                sub_info.update(img_info)
                image_items.append(img_info)
            elif efmt in {"csv", "tsv"}:
                tab = inspect_csv_or_tsv(edata, delimiter="\t" if efmt == "tsv" else ",")
                sub_info["row_count"] = tab["row_count"]
                columns = columns or tab["columns"]
                tabular_records.extend(tab["records"])
            elif efmt in {"json", "jsonl"}:
                j = inspect_json_or_jsonl(edata, fmt=efmt)
                sub_info["row_count"] = j["row_count"]
                if j.get("records"):
                    columns = list(dict.fromkeys([*columns, *j.get("columns", [])]))
                    tabular_records.extend(j["records"])
                for idx, txt in enumerate(j.get("texts") or []):
                    text_docs.append({"id": f"{ename}:{idx}", "text": txt})
            elif efmt == "txt":
                decoded = edata.decode("utf-8", errors="replace")
                sub_info["line_count"] = len(decoded.splitlines())
                text_docs.append({"id": ename, "text": decoded})
            sub_files.append(sub_info)

        result["files"] = sub_files
        if audio_items and not image_items:
            result["modality"] = "audio"
            result["audio_items"] = audio_items
        elif image_items and not audio_items:
            result["modality"] = "image"
            result["image_items"] = image_items
        elif tabular_records:
            result["modality"] = "tabular"
            result["columns"] = columns
            result["records"] = tabular_records
        elif text_docs:
            result["modality"] = "text"
            result["text_docs"] = text_docs
        elif audio_items or image_items:
            result["modality"] = "multimodal"
            result["audio_items"] = audio_items
            result["image_items"] = image_items
        if tabular_records and (audio_items or image_items):
            result["metadata_records"] = tabular_records
        return result

    if fmt in {"csv", "tsv"}:
        parsed = inspect_csv_or_tsv(content, delimiter="\t" if fmt == "tsv" else ",")
        result["modality"] = "tabular"
        result["columns"] = parsed["columns"]
        result["records"] = parsed["records"]
        result["malformed_rows"] = parsed["malformed_rows"]
        result["files"] = [{"filename": filename, "format": fmt, "size_bytes": len(content)}]
        return result

    if fmt in {"json", "jsonl"}:
        parsed = inspect_json_or_jsonl(content, fmt=fmt)
        if parsed.get("parse_error"):
            result["errors"].append(f"Invalid JSON syntax: {parsed['parse_error']}")
        records = parsed.get("records") or []
        texts = parsed.get("texts") or []
        result["files"] = [{"filename": filename, "format": fmt, "size_bytes": len(content)}]
        if records and not texts:
            result["modality"] = "tabular"
            result["columns"] = parsed.get("columns") or []
            result["records"] = records
        else:
            result["modality"] = "text"
            docs = [{"id": str(i), **r} for i, r in enumerate(records)] + [
                {"id": f"raw_{i}", "text": t} for i, t in enumerate(texts)
            ]
            result["text_docs"] = docs
            if records:
                result["records"] = records
                result["columns"] = parsed.get("columns") or []
        return result

    if fmt == "txt":
        text = content.decode("utf-8", errors="replace")
        docs = [{"id": f"line_{idx}", "text": line} for idx, line in enumerate(text.splitlines())]
        result["modality"] = "text"
        result["text_docs"] = docs
        result["files"] = [{"filename": filename, "format": fmt, "size_bytes": len(content)}]
        return result

    if fmt == "parquet":
        result["modality"] = "tabular"
        result["files"] = [{"filename": filename, "format": fmt, "size_bytes": len(content)}]
        if not parquet_dependency_available():
            result["partial_inspection"] = True
            result["dependency_missing"] = "pyarrow"
            result["warnings"] = ["Parquet signature validated; install pyarrow to inspect columnar rows and types."]
            return result
        import pyarrow.parquet as pq  # pragma: no cover - optional runtime dependency

        table = pq.read_table(io.BytesIO(content))  # pragma: no cover
        result["columns"] = table.column_names  # pragma: no cover
        result["records"] = table.to_pylist()  # pragma: no cover
        return result

    if fmt == "wav":
        wav_info = inspect_wav_bytes(content, filename)
        result["modality"] = "audio"
        result["audio_items"] = [wav_info]
        result["files"] = [wav_info]
        if wav_info.get("corrupted"):
            result["errors"].append(wav_info.get("error") or "Corrupted WAV file.")
        return result

    if fmt in {"png", "jpeg", "gif", "bmp", "webp"}:
        img_info = inspect_image_bytes(content, fmt, filename)
        result["modality"] = "image"
        result["image_items"] = [img_info]
        result["files"] = [img_info]
        if img_info.get("corrupted"):
            result["errors"].append(img_info.get("error") or "Corrupted image file.")
        return result

    return result
