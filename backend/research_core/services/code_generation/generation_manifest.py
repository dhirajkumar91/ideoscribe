"""Generation provenance manifest combining project, architecture, dataset, methodology, and checksums."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any


def build_generation_manifest(
    *,
    project_id: str,
    code_project_id: str,
    model_design_id: str,
    architecture_version_id: str | None,
    dataset_version_id: str | None,
    methodology_id: str,
    framework: str,
    framework_version: str | None,
    files: dict[str, str],
    source_revision: int = 1,
    llm_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    checksums: dict[str, str] = {}
    generated_files: list[dict[str, Any]] = []
    for rel_path, body in sorted(files.items()):
        encoded = body.encode("utf-8")
        digest = hashlib.sha256(encoded).hexdigest()
        checksums[rel_path] = digest
        generated_files.append({
            "relative_path": rel_path,
            "size_bytes": len(encoded),
            "sha256": digest,
        })

    manifest = {
        "project_id": project_id,
        "code_project_id": code_project_id,
        "model_design_id": model_design_id,
        "architecture_version_id": architecture_version_id,
        "dataset_version_id": dataset_version_id,
        "methodology_id": methodology_id,
        "framework": framework,
        "framework_version": framework_version or "unspecified",
        "generated_files": generated_files,
        "checksums": checksums,
        "generation_timestamp": datetime.now(timezone.utc).isoformat(),
        "source_revision": source_revision,
        "llm_metadata": dict(llm_metadata or {"provider": "deterministic_template", "model": "none"}),
    }
    canonical = json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    manifest["manifest_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return manifest
