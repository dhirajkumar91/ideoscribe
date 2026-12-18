"""Immutable dataset version manifest construction and SHA-256 verification."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class DatasetManifest(BaseModel):
    dataset_id: str
    version_id: str
    parent_version_id: str | None = None
    owner_id: str
    project_id: str
    storage_uri: str
    relative_path: str
    object_checksums: dict[str, str] = Field(default_factory=dict)
    total_size_bytes: int = Field(ge=1)
    file_count: int = Field(default=1, ge=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    schema_summary: dict[str, Any] = Field(default_factory=dict)
    inspection_report_id: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    manifest_sha256: str = ""

    def compute_digest(self) -> str:
        payload = self.model_dump(exclude={"manifest_sha256"})
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def with_sealed_digest(self) -> "DatasetManifest":
        digest = self.compute_digest()
        return self.model_copy(update={"manifest_sha256": digest})

    def verify_integrity(self) -> bool:
        return bool(self.manifest_sha256) and self.compute_digest() == self.manifest_sha256


def build_dataset_manifest(
    *,
    dataset_id: str,
    version_id: str,
    parent_version_id: str | None,
    owner_id: str,
    project_id: str,
    storage_uri: str,
    relative_path: str,
    sha256: str,
    size_bytes: int,
    files: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
    schema_summary: dict[str, Any] | None = None,
    inspection_report_id: str | None = None,
) -> dict[str, Any]:
    """Create an immutable sealed DatasetManifest dictionary."""
    checksums = {"primary": sha256}
    file_entries = files or []
    for entry in file_entries:
        name = str(entry.get("filename") or "").strip()
        if name and entry.get("sha256"):
            checksums[name] = str(entry["sha256"])

    manifest = DatasetManifest(
        dataset_id=dataset_id,
        version_id=version_id,
        parent_version_id=parent_version_id,
        owner_id=owner_id,
        project_id=project_id,
        storage_uri=storage_uri,
        relative_path=relative_path,
        object_checksums=checksums,
        total_size_bytes=max(1, int(size_bytes)),
        file_count=max(1, len(file_entries) or 1),
        metadata=dict(metadata or {}),
        schema_summary=dict(schema_summary or {}),
        inspection_report_id=inspection_report_id,
    ).with_sealed_digest()
    return manifest.model_dump(mode="json")
