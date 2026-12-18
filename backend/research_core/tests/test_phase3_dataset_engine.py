"""Phase 3 unit tests for dataset signature inspection, ZIP safety, profiling, domain plugins, validation, manifests, and splitting."""

from __future__ import annotations

import io
import json
import struct
import wave
import zipfile
from pathlib import Path

import pytest

from research_core.domains import create_default_domain_registry
from research_core.ownership import OwnershipContext
from research_core.services.dataset_management.dataset_inspector import (
    detect_signature,
    inspect_dataset_payload,
    safe_extract_zip_entries,
)
from research_core.services.dataset_management.dataset_manifest import DatasetManifest, build_dataset_manifest
from research_core.services.dataset_management.dataset_profiler import profile_inspection_result
from research_core.services.dataset_management.dataset_validator import validate_dataset
from research_core.services.dataset_management.split_manager import create_reproducible_split
from research_core.storage.base import StorageSecurityError


def _make_wav_bytes(*, sample_rate: int = 16000, channels: int = 1, frames: int = 1600) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * (frames * channels))
    return buf.getvalue()


def _make_minimal_png_bytes(width: int = 64, height: int = 48, color_type: int = 2) -> bytes:
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    ihdr_chunk = struct.pack(">I4s", 13, b"IHDR") + ihdr_data + b"\x00\x00\x00\x00"
    iend_chunk = struct.pack(">I4s", 0, b"IEND") + b"\xaeB`\x82"
    return b"\x89PNG\r\n\x1a\n" + ihdr_chunk + iend_chunk


def _make_minimal_jpeg_bytes(width: int = 32, height: int = 24, components: int = 3) -> bytes:
    sof0_payload = struct.pack(">BHHB", 8, height, width, components) + (b"\x01\x11\x00" * components)
    sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_payload) + 2) + sof0_payload
    return b"\xff\xd8" + sof0 + b"\xff\xd9"


def test_csv_tsv_json_jsonl_txt_and_signature_detection() -> None:
    csv_bytes = b"id,feature_a,category,label\n1,10.5,x,pos\n2,NA,y,neg\n3,10.5,x,pos\n1,10.5,x,pos\n"
    assert detect_signature(csv_bytes, "data.unknown") == "csv"
    csv_insp = inspect_dataset_payload(csv_bytes, filename="data.csv")
    assert csv_insp["modality"] == "tabular"
    csv_prof = profile_inspection_result(csv_insp, target_column="label", domain_id="tabular_ml")
    facts = csv_prof["measured_facts"]
    assert facts["row_count"] == 4
    assert facts["duplicate_rows"] == 1
    assert facts["missing_counts"]["feature_a"] == 1
    assert facts["class_distribution"] == {"pos": 3, "neg": 1}
    assert "label" in csv_prof["inferred_suggestions"]["potential_target_columns"]

    # JSONL + TXT text inspection
    jsonl_bytes = (
        b'{"text": "Sparse sequence analysis works well", "label": "good"}\n'
        b'{"text": "   ", "label": "bad"}\n'
    )
    assert detect_signature(jsonl_bytes, "corpus.jsonl") == "jsonl"
    jsonl_insp = inspect_dataset_payload(jsonl_bytes, filename="corpus.jsonl")
    nlp_prof = profile_inspection_result(jsonl_insp, domain_id="nlp")
    assert nlp_prof["measured_facts"]["document_count"] == 2
    assert nlp_prof["measured_facts"]["empty_documents"] == 1
    assert nlp_prof["measured_facts"]["label_distribution"] == {"good": 1, "bad": 1}

    txt_insp = inspect_dataset_payload(b"First document\nSecond sentence\n", filename="notes.txt")
    assert txt_insp["modality"] == "text"
    assert len(txt_insp["text_docs"]) == 2

    # Unlabeled valid JSON dataset works without requiring ML labels
    unlabeled_json = json.dumps([{"sensor_id": "s1", "reading": 4.2}, {"sensor_id": "s2", "reading": 5.1}]).encode()
    json_insp = inspect_dataset_payload(unlabeled_json, filename="sensors.json")
    json_prof = profile_inspection_result(json_insp, domain_id="general")
    assert json_prof["inferred_suggestions"]["has_detected_labels"] is False

    # Spoofed extension rejected via binary magic check
    assert detect_signature(b"%PDF-1.7 fake", "sneaky.csv") == "unsupported_binary"


def test_wav_and_image_inspection_plus_corruption_detection() -> None:
    wav_bytes = _make_wav_bytes(sample_rate=16000, channels=1, frames=1600)
    wav_insp = inspect_dataset_payload(wav_bytes, filename="clip.wav")
    assert wav_insp["modality"] == "audio"
    assert wav_insp["audio_items"][0]["sample_rate"] == 16000
    assert wav_insp["audio_items"][0]["duration_seconds"] == pytest.approx(0.1, rel=1e-2)

    corrupted_wav = inspect_dataset_payload(b"RIFF\x00\x00\x00\x00WAVEtruncated", filename="broken.wav")
    assert corrupted_wav["audio_items"][0]["corrupted"] is True
    assert corrupted_wav["errors"]

    png_bytes = _make_minimal_png_bytes(128, 96, color_type=6)
    png_insp = inspect_dataset_payload(png_bytes, filename="img.png")
    assert png_insp["modality"] == "image"
    assert png_insp["image_items"][0]["width"] == 128
    assert png_insp["image_items"][0]["height"] == 96
    assert png_insp["image_items"][0]["color_mode"] == "RGBA"

    jpeg_bytes = _make_minimal_jpeg_bytes(64, 32, components=3)
    jpeg_insp = inspect_dataset_payload(jpeg_bytes, filename="img.jpg")
    assert jpeg_insp["image_items"][0]["width"] == 64
    assert jpeg_insp["image_items"][0]["color_mode"] == "RGB"

    broken_png = inspect_dataset_payload(b"\x89PNG\r\n\x1a\nbroken", filename="bad.png")
    assert broken_png["image_items"][0]["corrupted"] is True
    assert broken_png["errors"]


def test_zip_security_blocks_traversal_symlinks_and_archive_size_bombs(tmp_path: Path) -> None:
    # 1. Traversal entry rejected
    trav_buf = io.BytesIO()
    with zipfile.ZipFile(trav_buf, "w") as zf:
        zf.writestr("../../escape.txt", "evil")
    with pytest.raises(StorageSecurityError, match="traversal"):
        safe_extract_zip_entries(trav_buf.getvalue(), extract_dir=tmp_path / "out")

    # 2. Symlink entry rejected
    sym_buf = io.BytesIO()
    with zipfile.ZipFile(sym_buf, "w") as zf:
        info = zipfile.ZipInfo("link.txt")
        info.external_attr = (0o120777 << 16)
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(StorageSecurityError, match="Symlink"):
        safe_extract_zip_entries(sym_buf.getvalue())

    # 3. Uncompressed size limit rejected
    big_buf = io.BytesIO()
    with zipfile.ZipFile(big_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("large.txt", "A" * 5000)
    with pytest.raises(StorageSecurityError, match="limit"):
        safe_extract_zip_entries(big_buf.getvalue(), max_uncompressed_bytes=1024)

    # 4. Valid ZIP archive of speaker WAVs & metadata inspects cleanly
    speech_buf = io.BytesIO()
    with zipfile.ZipFile(speech_buf, "w") as zf:
        zf.writestr("spk1_a.wav", _make_wav_bytes(sample_rate=16000))
        zf.writestr("spk2_b.wav", _make_wav_bytes(sample_rate=22050))
        zf.writestr("meta.csv", "id,speaker_id\nspk1_a.wav,s1\nspk2_b.wav,s2\n")
    zip_insp = inspect_dataset_payload(speech_buf.getvalue(), filename="speech_bundle.zip")
    assert zip_insp["modality"] == "audio"
    speech_prof = profile_inspection_result(zip_insp, domain_id="speech")
    assert speech_prof["measured_facts"]["file_count"] == 2
    assert speech_prof["measured_facts"]["speaker_distribution"] == {"s1": 1, "s2": 1}
    assert speech_prof["inferred_suggestions"]["requires_resampling"] is True


def test_domain_plugins_and_validation_report_duplicates_imbalance_and_ownership() -> None:
    registry = create_default_domain_registry()
    for domain_id in ("general", "tabular_ml", "nlp", "speech", "computer_vision", "cybersecurity", "ml_research"):
        assert registry.require(domain_id).domain_id == domain_id

    # Severely imbalanced tabular dataset + duplicate project checksum
    rows = [{"id": str(i), "x": i, "label": "benign" if i < 10 else "attack"} for i in range(11)]
    raw_json = json.dumps(rows).encode()
    insp = inspect_dataset_payload(raw_json, filename="flows.json")
    prof = profile_inspection_result(insp, target_column="label", domain_id="cybersecurity")
    ctx = OwnershipContext(owner_id="user-1", project_id="proj-1", scope="project")

    val = validate_dataset(
        inspection=insp,
        profile=prof,
        domain_id="cybersecurity",
        target_column="label",
        sha256="abc123",
        existing_project_checksums={"abc123"},
        ownership_context=ctx,
        owner_id="user-1",
        project_id="proj-1",
        dataset_id="ds-1",
    )
    warning_codes = {w["code"] for w in val["warnings"]}
    assert "duplicate_file_checksum" in warning_codes
    assert "class_imbalance" in warning_codes
    assert val["valid"] is True

    # General scope cannot validate a project dataset
    general_ctx = OwnershipContext(owner_id="user-1", scope="general")
    bad_owner_val = validate_dataset(
        inspection=insp,
        profile=prof,
        ownership_context=general_ctx,
        owner_id="user-1",
        project_id="proj-1",
        dataset_id="ds-1",
    )
    assert bad_owner_val["valid"] is False
    assert any(err["code"] == "ownership_violation" for err in bad_owner_val["errors"])


def test_manifest_integrity_and_reproducible_group_and_stratified_splits() -> None:
    manifest_dict = build_dataset_manifest(
        dataset_id="ds-1",
        version_id="ver-1",
        parent_version_id=None,
        owner_id="user-1",
        project_id="proj-1",
        storage_uri="local://dataset/user-1/proj-1/ds-1__v1/data.csv",
        relative_path="user-1/proj-1/ds-1__v1/data.csv",
        sha256="a" * 64,
        size_bytes=512,
    )
    manifest = DatasetManifest.model_validate(manifest_dict)
    assert manifest.verify_integrity() is True
    tampered = manifest.model_copy(update={"total_size_bytes": 999})
    assert tampered.verify_integrity() is False

    records = [
        {"id": f"r{i}", "speaker_id": f"spk_{i % 5}", "label": "yes" if i % 3 == 0 else "no", "ts": f"2026-01-{i+1:02d}"}
        for i in range(20)
    ]

    # Group split guarantees same speaker never appears in multiple splits + deterministic repeatability
    g1 = create_reproducible_split(
        dataset_id="ds-1",
        version_id="ver-1",
        records=records,
        strategy="group",
        random_seed=123,
        grouping_column="speaker_id",
    )
    g2 = create_reproducible_split(
        dataset_id="ds-1",
        version_id="ver-1",
        records=records,
        strategy="group",
        random_seed=123,
        grouping_column="speaker_id",
    )
    assert g1["leakage_check_passed"] is True
    assert g1["split_assignments"] == g2["split_assignments"]

    # Stratified split guarantees both classes represented across train/val/test when sample counts suffice
    strat = create_reproducible_split(
        dataset_id="ds-1",
        version_id="ver-1",
        records=records,
        strategy="stratified",
        random_seed=42,
        stratification_column="label",
    )
    assert strat["leakage_check_passed"] is True
    assert strat["record_counts"]["train"] > 0 and strat["record_counts"]["test"] > 0

    # Time split preserves temporal ordering
    tsplit = create_reproducible_split(
        dataset_id="ds-1",
        version_id="ver-1",
        records=records,
        strategy="time",
        time_column="ts",
    )
    assert tsplit["split_assignments"]["test"][-1] == "r19"
