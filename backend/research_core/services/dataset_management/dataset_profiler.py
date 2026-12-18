"""Dataset profiling separating measured facts from inferred suggestions."""

from __future__ import annotations

import json
import math
import statistics
from collections import Counter
from typing import Any

_TARGET_NAME_HINTS = ("label", "target", "class", "category", "outcome", "y", "attack_cat", "diagnosis")
_TEXT_KEY_HINTS = ("text", "document", "content", "sentence", "transcript", "abstract", "body")


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and value.strip().lower() in {"", "na", "n/a", "null", "none", "nan"}:
        return True
    return False


def _try_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if math.isnan(float(value)):
            return None
        return float(value)
    if isinstance(value, str):
        try:
            parsed = float(value.strip())
            if math.isnan(parsed):
                return None
            return parsed
        except ValueError:
            return None
    return None


def _profile_tabular(records: list[dict[str, Any]], columns: list[str], target_column: str | None) -> dict[str, Any]:
    row_count = len(records)
    col_count = len(columns)
    missing_counts: dict[str, int] = {}
    missing_pct: dict[str, float] = {}
    col_types: dict[str, str] = {}
    numeric_stats: dict[str, dict[str, float]] = {}
    categorical_distributions: dict[str, dict[str, int]] = {}
    numeric_cols: list[str] = []

    row_signatures = [json.dumps(r, sort_keys=True, ensure_ascii=False, default=str) for r in records]
    duplicate_rows = max(0, len(row_signatures) - len(set(row_signatures)))

    total_cells = row_count * col_count
    total_missing = 0

    for col in columns:
        vals = [r.get(col) for r in records]
        miss = sum(1 for v in vals if _is_missing(v))
        missing_counts[col] = miss
        missing_pct[col] = round((miss / row_count) * 100.0, 2) if row_count else 0.0
        total_missing += miss

        non_missing = [v for v in vals if not _is_missing(v)]
        nums = [_try_float(v) for v in non_missing]
        if non_missing and all(n is not None for n in nums):
            clean_nums = [n for n in nums if n is not None]
            is_all_int = all(float(n).is_integer() for n in clean_nums)
            col_types[col] = "integer" if is_all_int else "float"
            numeric_cols.append(col)
            numeric_stats[col] = {
                "min": min(clean_nums),
                "max": max(clean_nums),
                "mean": round(statistics.fmean(clean_nums), 4),
                "std": round(statistics.pstdev(clean_nums), 4) if len(clean_nums) > 1 else 0.0,
            }
        else:
            col_types[col] = "categorical_or_text"
            counts = Counter(str(v).strip() for v in non_missing)
            categorical_distributions[col] = dict(counts.most_common(10))

    potential_targets: list[str] = []
    for col in columns:
        lower = col.lower()
        distinct_count = len({str(r.get(col)) for r in records if not _is_missing(r.get(col))})
        if lower in _TARGET_NAME_HINTS or (1 < distinct_count <= min(12, max(2, row_count // 2))):
            potential_targets.append(col)

    class_distribution: dict[str, int] | None = None
    if target_column and target_column in columns:
        target_vals = [str(r.get(target_column)).strip() for r in records if not _is_missing(r.get(target_column))]
        class_distribution = dict(Counter(target_vals))

    return {
        "measured_facts": {
            "modality": "tabular",
            "row_count": row_count,
            "column_count": col_count,
            "columns": columns,
            "column_types": col_types,
            "numeric_columns": numeric_cols,
            "missing_counts": missing_counts,
            "missing_percentages": missing_pct,
            "overall_missing_percent": round((total_missing / total_cells) * 100.0, 2) if total_cells else 0.0,
            "duplicate_rows": duplicate_rows,
            "numeric_statistics": numeric_stats,
            "categorical_distributions": categorical_distributions,
            "class_distribution": class_distribution,
        },
        "inferred_suggestions": {
            "potential_target_columns": potential_targets,
            "has_detected_labels": bool(class_distribution),
        },
    }


def _detect_language_hint(text: str) -> str:
    if not text.strip():
        return "empty"
    ascii_letters = sum(1 for ch in text if "a" <= ch.lower() <= "z")
    alpha = sum(1 for ch in text if ch.isalpha())
    if alpha == 0:
        return "numeric_or_symbolic"
    if ascii_letters / float(alpha) > 0.85:
        return "en_latin_likely"
    return "non_ascii_or_multilingual"


def _profile_text(docs: list[dict[str, Any]], label_column: str | None) -> dict[str, Any]:
    char_lengths: list[int] = []
    token_lengths: list[int] = []
    empty_docs = 0
    labels: list[str] = []
    lang_counter: Counter[str] = Counter()

    for doc in docs:
        text_val = ""
        for hint in _TEXT_KEY_HINTS:
            if hint in doc and doc[hint] is not None:
                text_val = str(doc[hint])
                break
        if not text_val and len(doc) == 1:
            text_val = str(next(iter(doc.values())))
        stripped = text_val.strip()
        if not stripped:
            empty_docs += 1
        char_lengths.append(len(stripped))
        token_lengths.append(len(stripped.split()))
        lang_counter[_detect_language_hint(stripped)] += 1
        lbl_key = label_column or ("label" if "label" in doc else None)
        if lbl_key and not _is_missing(doc.get(lbl_key)):
            labels.append(str(doc[lbl_key]).strip())

    return {
        "measured_facts": {
            "modality": "text",
            "document_count": len(docs),
            "empty_documents": empty_docs,
            "char_length_stats": {
                "min": min(char_lengths) if char_lengths else 0,
                "max": max(char_lengths) if char_lengths else 0,
                "mean": round(statistics.fmean(char_lengths), 2) if char_lengths else 0.0,
            },
            "token_length_stats": {
                "min": min(token_lengths) if token_lengths else 0,
                "max": max(token_lengths) if token_lengths else 0,
                "mean": round(statistics.fmean(token_lengths), 2) if token_lengths else 0.0,
            },
            "label_distribution": dict(Counter(labels)) if labels else None,
        },
        "inferred_suggestions": {
            "language_estimates": dict(lang_counter),
            "is_labeled": bool(labels),
        },
    }


def _profile_audio(audio_items: list[dict[str, Any]], metadata_records: list[dict[str, Any]] | None) -> dict[str, Any]:
    valid = [a for a in audio_items if not a.get("corrupted")]
    corrupted = [a.get("filename") or "unknown" for a in audio_items if a.get("corrupted")]
    sr_dist = dict(Counter(str(a["sample_rate"]) for a in valid if a.get("sample_rate")))
    ch_dist = dict(Counter(str(a["channels"]) for a in valid if a.get("channels")))
    durations = [float(a["duration_seconds"]) for a in valid if a.get("duration_seconds") is not None]

    speaker_dist: dict[str, int] | None = None
    if metadata_records:
        speakers = [
            str(rec["speaker_id"]).strip()
            for rec in metadata_records
            if not _is_missing(rec.get("speaker_id"))
        ]
        if speakers:
            speaker_dist = dict(Counter(speakers))

    return {
        "measured_facts": {
            "modality": "audio",
            "file_count": len(audio_items),
            "valid_file_count": len(valid),
            "corrupted_files": corrupted,
            "sample_rate_distribution": sr_dist,
            "channel_count_distribution": ch_dist,
            "duration_stats_seconds": {
                "min": min(durations) if durations else 0.0,
                "max": max(durations) if durations else 0.0,
                "mean": round(statistics.fmean(durations), 4) if durations else 0.0,
                "total": round(sum(durations), 4) if durations else 0.0,
            },
            "speaker_distribution": speaker_dist,
        },
        "inferred_suggestions": {
            "requires_resampling": len(sr_dist) > 1,
            "recommended_split_strategy": "group" if speaker_dist else "random",
        },
    }


def _profile_images(image_items: list[dict[str, Any]], metadata_records: list[dict[str, Any]] | None) -> dict[str, Any]:
    valid = [img for img in image_items if not img.get("corrupted")]
    corrupted = [img.get("filename") or "unknown" for img in image_items if img.get("corrupted")]
    dims = dict(Counter(f"{img['width']}x{img['height']}" for img in valid if img.get("width") and img.get("height")))
    modes = dict(Counter(str(img["color_mode"]) for img in valid if img.get("color_mode")))

    class_dist: dict[str, int] | None = None
    if metadata_records:
        labels = [
            str(rec.get("label") or rec.get("class") or "").strip()
            for rec in metadata_records
            if not _is_missing(rec.get("label") or rec.get("class"))
        ]
        if labels:
            class_dist = dict(Counter(labels))
    else:
        # Check folder-structured class naming inside ZIPs (e.g., cats/img1.png)
        folder_labels = [
            img["filename"].split("/")[0]
            for img in valid
            if isinstance(img.get("filename"), str) and "/" in img["filename"]
        ]
        if len(set(folder_labels)) >= 2:
            class_dist = dict(Counter(folder_labels))

    return {
        "measured_facts": {
            "modality": "image",
            "image_count": len(image_items),
            "valid_image_count": len(valid),
            "corrupted_files": corrupted,
            "dimensions_distribution": dims,
            "color_modes": modes,
            "class_distribution": class_dist,
        },
        "inferred_suggestions": {
            "is_labeled": bool(class_dist),
            "requires_channel_normalization": len(modes) > 1,
        },
    }


def profile_inspection_result(
    inspection: dict[str, Any],
    *,
    target_column: str | None = None,
    domain_id: str = "general",
) -> dict[str, Any]:
    """Generate structured profile explicitly separating measured facts from inferred suggestions."""
    modality = inspection.get("modality") or "unknown"
    metadata_records = inspection.get("metadata_records")

    if modality == "audio":
        return _profile_audio(inspection.get("audio_items") or [], metadata_records)
    if modality == "image":
        return _profile_images(inspection.get("image_items") or [], metadata_records)
    if modality == "text" or (domain_id == "nlp" and (inspection.get("text_docs") or inspection.get("records"))):
        docs = inspection.get("text_docs") or inspection.get("records") or []
        return _profile_text(docs, target_column)
    if modality == "tabular":
        return _profile_tabular(
            inspection.get("records") or [],
            inspection.get("columns") or [],
            target_column,
        )

    return {
        "measured_facts": {
            "modality": modality,
            "file_count": len(inspection.get("files") or []),
            "size_bytes": inspection.get("size_bytes", 0),
        },
        "inferred_suggestions": {},
    }
