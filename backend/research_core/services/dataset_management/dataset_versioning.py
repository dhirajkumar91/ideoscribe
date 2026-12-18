"""Immutable append-only dataset versioning helpers."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from research_core.exceptions import ResearchInputValidationError
from research_core.services.dataset_management.dataset_manifest import build_dataset_manifest
from research_core.storage.base import StoredObjectRef


def next_version_number(existing_versions: list[dict[str, Any]]) -> int:
    if not existing_versions:
        return 1
    return max(int(v.get("version_number") or 0) for v in existing_versions) + 1


def prepare_immutable_version(
    *,
    dataset_id: str,
    owner_id: str,
    project_id: str,
    existing_versions: list[dict[str, Any]],
    parent_version_id: str | None,
    stored_ref: StoredObjectRef,
    file_count: int = 1,
    files_manifest: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
    schema_summary: dict[str, Any] | None = None,
    inspection_report_id: str | None = None,
) -> dict[str, Any]:
    """Create metadata and sealed manifest for a new immutable dataset version."""
    if parent_version_id:
        valid_parents = {str(v.get("id")) for v in existing_versions}
        if parent_version_id not in valid_parents:
            raise ResearchInputValidationError(f"Unknown parent_version_id: {parent_version_id}")

    version_id = str(uuid4())
    version_number = next_version_number(existing_versions)
    manifest = build_dataset_manifest(
        dataset_id=dataset_id,
        version_id=version_id,
        parent_version_id=parent_version_id,
        owner_id=owner_id,
        project_id=project_id,
        storage_uri=stored_ref.storage_uri,
        relative_path=stored_ref.relative_path,
        sha256=stored_ref.sha256,
        size_bytes=stored_ref.size_bytes,
        files=files_manifest,
        metadata=metadata,
        schema_summary=schema_summary,
        inspection_report_id=inspection_report_id,
    )
    return {
        "id": version_id,
        "dataset_id": dataset_id,
        "project_id": project_id,
        "owner_id": owner_id,
        "version_number": version_number,
        "parent_version_id": parent_version_id,
        "storage_uri": stored_ref.storage_uri,
        "relative_path": stored_ref.relative_path,
        "filename": stored_ref.filename,
        "sha256": stored_ref.sha256,
        "size_bytes": stored_ref.size_bytes,
        "file_count": max(1, int(file_count)),
        "manifest": manifest,
        "schema_summary": dict(schema_summary or {}),
        "inspection_report_id": inspection_report_id,
        "status": "ready",
        "is_locked": True,
    }
