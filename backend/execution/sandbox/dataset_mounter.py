"""Read-only verified dataset and split staging for sandboxed job containers."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from adapters.storage.local_stores import LocalDatasetStore
from research_core.exceptions import ResearchInputValidationError
from research_core.storage.base import DatasetStore, StorageSecurityError, StoredObjectRef


def stage_verified_dataset_for_job(
    *,
    dataset_version: dict[str, Any],
    dataset_split: dict[str, Any],
    staging_dir: Path,
    dataset_store: DatasetStore | None = None,
    max_dataset_bytes: int = 500 * 1024 * 1024,
) -> Path:
    """Verify SHA-256 of dataset bytes and write read-only data + split manifest for mounting."""
    if dataset_split.get("status") != "approved":
        raise ResearchInputValidationError("Cannot mount an unapproved dataset split.")
    if not dataset_split.get("leakage_check_passed", True):
        raise ResearchInputValidationError("Dataset split failed leakage validation.")

    staging = Path(staging_dir).expanduser().resolve()
    staging.mkdir(parents=True, exist_ok=True)

    store = dataset_store
    if store is None:
        from research_core.config import PlatformSettings

        store = LocalDatasetStore(PlatformSettings.from_env().storage.datasets_dir, max_bytes=max_dataset_bytes)

    manifest = dataset_version.get("manifest") or {}
    object_id = manifest.get("object_id") or f"{dataset_version['dataset_id']}__v{dataset_version['version_number']}"
    ref = StoredObjectRef(
        object_id=object_id,
        kind="dataset",
        owner_id=dataset_version["owner_id"],
        project_id=dataset_version["project_id"],
        relative_path=dataset_version["relative_path"],
        filename=dataset_version["filename"],
        sha256=dataset_version["sha256"],
        size_bytes=int(dataset_version["size_bytes"]),
        storage_uri=dataset_version["storage_uri"],
    )
    raw_bytes = store.get_dataset_bytes(ref)
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if actual_sha != dataset_version["sha256"]:
        raise StorageSecurityError("Dataset checksum mismatch detected prior to execution mount.")

    safe_filename = Path(dataset_version["filename"]).name
    (staging / safe_filename).write_bytes(raw_bytes)
    (staging / "split_manifest.json").write_text(
        json.dumps(
            {
                "dataset_version_id": dataset_version["id"],
                "dataset_sha256": actual_sha,
                "split_id": dataset_split["id"],
                "strategy": dataset_split.get("strategy"),
                "random_seed": dataset_split.get("random_seed"),
                "split_assignments": dataset_split.get("split_assignments") or {},
                "test_holdout_policy": "Test split reserved strictly for locked final evaluation.",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return staging
