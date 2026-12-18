"""Immutable workspace snapshot manifest construction and checksum verification."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class WorkspaceManifest(BaseModel):
    code_project_id: str
    version_number: int = Field(ge=1)
    parent_version_number: int | None = None
    owner_id: str
    project_id: str
    files: dict[str, dict[str, Any]] = Field(default_factory=dict)
    total_size_bytes: int = Field(ge=0)
    file_count: int = Field(ge=0)
    change_summary: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    manifest_sha256: str = ""

    def compute_digest(self) -> str:
        payload = self.model_dump(exclude={"manifest_sha256"})
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def seal(self) -> "WorkspaceManifest":
        return self.model_copy(update={"manifest_sha256": self.compute_digest()})

    def verify(self) -> bool:
        return bool(self.manifest_sha256) and self.compute_digest() == self.manifest_sha256


def build_workspace_manifest(
    *,
    code_project_id: str,
    version_number: int,
    parent_version_number: int | None,
    owner_id: str,
    project_id: str,
    files_map: dict[str, str],
    change_summary: str = "",
) -> dict[str, Any]:
    file_meta: dict[str, dict[str, Any]] = {}
    total = 0
    for rel, text in sorted(files_map.items()):
        encoded = text.encode("utf-8")
        total += len(encoded)
        file_meta[rel] = {
            "size_bytes": len(encoded),
            "sha256": hashlib.sha256(encoded).hexdigest(),
        }
    return WorkspaceManifest(
        code_project_id=code_project_id,
        version_number=version_number,
        parent_version_number=parent_version_number,
        owner_id=owner_id,
        project_id=project_id,
        files=file_meta,
        total_size_bytes=total,
        file_count=len(file_meta),
        change_summary=change_summary,
    ).seal().model_dump(mode="json")
