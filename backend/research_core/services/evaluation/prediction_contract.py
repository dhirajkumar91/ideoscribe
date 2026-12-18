"""Streamed/chunked prediction artifact loading, validation, alignment, and split isolation."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterator

from research_core.exceptions import ResearchInputValidationError
from research_core.services.evaluation.schemas import PredictionRecord
from research_core.storage.base import ExperimentArtifactStore, StorageSecurityError, StoredObjectRef

MAX_PREDICTION_ARTIFACT_BYTES = 128 * 1024 * 1024  # 128 MB hard safety ceiling
CHUNK_SIZE = 1000


def load_and_verify_prediction_bytes(
    *,
    artifact: dict[str, Any],
    owner_id: str,
    project_id: str,
    artifact_store: ExperimentArtifactStore,
) -> bytes:
    """Verify SHA-256 and storage containment when reading a Phase 6 prediction artifact."""
    storage_uri = str(artifact.get("storage_uri") or "")
    prefix = "local://experiment_artifact/"
    if not storage_uri.startswith(prefix):
        raise StorageSecurityError("Artifact storage_uri must reference platform ExperimentArtifactStore.")
    rel_path = storage_uri[len(prefix):]
    parts = rel_path.split("/")
    if len(parts) != 4:
        raise StorageSecurityError("Malformed stored artifact reference.")
    ref = StoredObjectRef(
        object_id=parts[2],
        kind="experiment_artifact",
        owner_id=owner_id,
        project_id=project_id,
        relative_path=rel_path,
        filename=parts[3],
        sha256=artifact["sha256"],
        size_bytes=int(artifact["size_bytes"]),
        storage_uri=storage_uri,
        content_type=artifact.get("media_type") or "application/json",
    )
    if int(artifact.get("size_bytes") or 0) > MAX_PREDICTION_ARTIFACT_BYTES:
        raise ResearchInputValidationError(
            f"Prediction artifact exceeds configured {MAX_PREDICTION_ARTIFACT_BYTES} byte limit."
        )
    raw = artifact_store.get_artifact(ref)
    actual_sha = hashlib.sha256(raw).hexdigest()
    if actual_sha != artifact["sha256"]:
        raise StorageSecurityError("Prediction artifact SHA-256 checksum verification failed.")
    return raw


def iter_prediction_chunks(
    raw_bytes: bytes,
    *,
    expected_split_name: str,
    authorized_sample_ids: set[str] | None = None,
    chunk_size: int = CHUNK_SIZE,
) -> Iterator[list[PredictionRecord]]:
    """Stream-parse JSONL or JSON prediction records with uniqueness, alignment, and split checks."""
    text = raw_bytes.decode("utf-8")
    stripped = text.lstrip()
    seen_sample_ids: set[str] = set()
    target_split = expected_split_name.strip().lower()
    batch: list[PredictionRecord] = []

    def _validate_record(item: Any) -> PredictionRecord:
        if not isinstance(item, dict):
            raise ResearchInputValidationError("Each prediction record must be a JSON object.")
        if item.get("prediction") is None or item.get("ground_truth") is None:
            raise ResearchInputValidationError("Prediction record missing non-null prediction or ground_truth.")
        rec = PredictionRecord.model_validate(item)
        if rec.sample_id in seen_sample_ids:
            raise ResearchInputValidationError(f"Duplicate prediction sample_id detected: '{rec.sample_id}'.")
        seen_sample_ids.add(rec.sample_id)
        if rec.split_name and rec.split_name.strip().lower() != target_split:
            raise ResearchInputValidationError(
                f"Prediction record '{rec.sample_id}' belongs to split '{rec.split_name}', expected '{expected_split_name}'."
            )
        if authorized_sample_ids is not None and rec.sample_id not in authorized_sample_ids:
            raise ResearchInputValidationError(
                f"Prediction record '{rec.sample_id}' does not belong to authorized split membership."
            )
        return rec

    parsed_single = None
    if stripped.startswith("[") or stripped.startswith("{"):
        try:
            parsed_single = json.loads(text)
        except json.JSONDecodeError:
            parsed_single = None
    if parsed_single is not None:
        if isinstance(parsed_single, dict) and "sample_id" in parsed_single:
            records_raw = [parsed_single]
        elif isinstance(parsed_single, dict):
            records_raw = parsed_single.get("predictions", [])
        else:
            records_raw = parsed_single
        if not isinstance(records_raw, list):
            raise ResearchInputValidationError("JSON prediction payload must be a list or {\"predictions\": [...]}.")
        for item in records_raw:
            batch.append(_validate_record(item))
            if len(batch) >= chunk_size:
                yield batch
                batch = []
    else:
        for line_num, line in enumerate(text.splitlines(), start=1):
            line_clean = line.strip()
            if not line_clean:
                continue
            try:
                item = json.loads(line_clean)
            except json.JSONDecodeError as exc:
                raise ResearchInputValidationError(f"Invalid JSONL prediction record on line {line_num}: {exc}") from exc
            batch.append(_validate_record(item))
            if len(batch) >= chunk_size:
                yield batch
                batch = []

    if batch:
        yield batch
    if not seen_sample_ids:
        raise ResearchInputValidationError("Prediction artifact contains zero valid prediction records.")
