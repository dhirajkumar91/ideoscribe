"""Secure artifact collection and registration through LocalExperimentArtifactStore."""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from adapters.storage.local_stores import LocalExperimentArtifactStore
from execution.sandbox.security_policy import SecurityPolicyViolationError
from research_core.exceptions import ResearchCoreError
from research_core.storage.base import ExperimentArtifactStore

ALLOWED_ARTIFACT_EXTENSIONS = frozenset({
    ".json", ".jsonl", ".csv", ".txt", ".log", ".yaml", ".yml",
    ".pt", ".pth", ".safetensors", ".onnx", ".keras", ".h5",
    ".png", ".jpg", ".jpeg", ".svg", ".npy", ".npz",
})


class ArtifactCollectionError(ResearchCoreError):
    """Raised when sandbox output violates safety, extension, size, or count policies."""


def _classify_artifact(rel_path: str) -> str:
    lower = rel_path.lower()
    if lower.endswith((".pt", ".pth", ".safetensors", ".onnx", ".keras", ".h5")):
        return "checkpoint"
    if lower.endswith((".png", ".jpg", ".jpeg", ".svg")):
        return "plot"
    if "metric" in lower:
        return "metrics"
    if "predict" in lower:
        return "predictions"
    if "eval" in lower:
        return "evaluation"
    if "manifest" in lower:
        return "manifest"
    if "summary" in lower:
        return "summary"
    if lower.endswith((".yaml", ".yml")) or "config" in lower:
        return "config"
    if lower.endswith(".log"):
        return "log"
    return "research_output"


def collect_sandbox_artifacts(
    *,
    output_dir: Path,
    owner_id: str,
    project_id: str,
    job_id: str,
    artifact_store: ExperimentArtifactStore | None = None,
    max_files: int = 50,
    max_total_bytes: int = 256 * 1024 * 1024,
    max_single_file_bytes: int = 128 * 1024 * 1024,
) -> list[dict[str, Any]]:
    """Verify safety rules on sandbox output directory and persist artifacts into ExperimentArtifactStore."""
    root = Path(output_dir).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        return []
    if root.is_symlink():
        raise ArtifactCollectionError("Output root cannot be a symlink.")

    store = artifact_store
    if store is None:
        from research_core.config import PlatformSettings

        store = LocalExperimentArtifactStore(
            PlatformSettings.from_env().storage.experiment_artifacts_dir,
            max_bytes=max_single_file_bytes,
        )

    collected: list[dict[str, Any]] = []
    total_bytes = 0

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        cur_dir = Path(dirpath)
        if cur_dir.is_symlink():
            raise SecurityPolicyViolationError("Symlink directory rejected inside execution output.")
        for d in dirnames:
            if (cur_dir / d).is_symlink():
                raise SecurityPolicyViolationError(f"Symlink subdirectory '{d}' rejected inside execution output.")
        dirnames.sort()

        for fname in sorted(filenames):
            fpath = cur_dir / fname
            if fpath.is_symlink():
                raise SecurityPolicyViolationError(f"Symlink artifact '{fname}' rejected.")
            resolved = fpath.resolve()
            if not resolved.is_relative_to(root):
                raise SecurityPolicyViolationError(f"Artifact path escapes output root: '{fname}'.")

            rel_posix = resolved.relative_to(root).as_posix()
            if ".." in rel_posix.split("/") or "\x00" in rel_posix:
                raise SecurityPolicyViolationError(f"Unsafe artifact relative path: '{rel_posix}'.")

            if len(collected) >= max_files:
                raise ArtifactCollectionError(f"Execution exceeded maximum artifact file count ({max_files}).")

            ext = resolved.suffix.lower()
            if ext not in ALLOWED_ARTIFACT_EXTENSIONS:
                raise ArtifactCollectionError(f"Unsupported artifact extension '{ext}' on '{rel_posix}'.")

            data = resolved.read_bytes()
            if len(data) == 0:
                continue
            if len(data) > max_single_file_bytes:
                raise ArtifactCollectionError(f"Artifact '{rel_posix}' exceeds per-file size limit ({max_single_file_bytes} bytes).")

            total_bytes += len(data)
            if total_bytes > max_total_bytes:
                raise ArtifactCollectionError(f"Total collected artifact size exceeds {max_total_bytes} bytes.")

            media_type = (
                "application/x-ndjson"
                if ext == ".jsonl"
                else (mimetypes.guess_type(fname)[0] or "application/octet-stream")
            )
            # Flatten nested subpaths safely into unique filename segment for LocalExperimentArtifactStore
            safe_store_name = rel_posix.replace("/", "__")
            stored_ref = store.store_artifact(
                owner_id=owner_id,
                project_id=project_id,
                experiment_id=f"job_{job_id}",
                filename=safe_store_name,
                content=data,
                content_type=media_type,
            )
            collected.append({
                "id": str(uuid4()),
                "job_id": job_id,
                "project_id": project_id,
                "owner_id": owner_id,
                "relative_path": rel_posix,
                "artifact_type": _classify_artifact(rel_posix),
                "size_bytes": stored_ref.size_bytes,
                "sha256": stored_ref.sha256,
                "media_type": media_type,
                "storage_uri": stored_ref.storage_uri,
            })
    return collected
