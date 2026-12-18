"""Storage path validation and project-isolation checks reusing Phase 0 config."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from research_core.config import PlatformSettings
from research_core.storage.base import StorageSecurityError

_FORBIDDEN_ROOT_STRINGS = frozenset({"/", "c:", "c:/", "/etc", "/root", "/home", "/var", "/usr", "/bin"})
_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

STORAGE_ROLES = (
    "research_storage_root",
    "project_storage",
    "dataset_storage",
    "processed_datasets",
    "model_source_code",
    "model_cache",
    "checkpoints",
    "experiment_logs",
    "experiment_artifacts",
    "manuscripts",
)


def _check_path_safety(raw_path: str | Path, *, label: str) -> Path:
    text = str(raw_path or "").strip()
    if not text or "\x00" in text:
        raise StorageSecurityError(f"Storage path for '{label}' cannot be empty or contain null bytes.")
    normalized = text.replace("\\", "/")
    if ".." in normalized.split("/"):
        raise StorageSecurityError(f"Path traversal ('..') is forbidden in '{label}' storage path.")
    lowered = normalized.rstrip("/").lower() or "/"
    if lowered in _FORBIDDEN_ROOT_STRINGS or "docker.sock" in lowered:
        raise StorageSecurityError(f"System or privileged path is forbidden for '{label}'.")
    return Path(text).expanduser().resolve()


def _safe_project_segment(project_id: str | None) -> str:
    if not project_id:
        return "shared"
    cleaned = str(project_id).strip()
    if not cleaned or ".." in cleaned or "/" in cleaned or "\\" in cleaned or not _SAFE_SEGMENT.match(cleaned):
        raise StorageSecurityError("Invalid project_id for storage path isolation.")
    return cleaned


def default_storage_paths(
    *,
    project_id: str | None = None,
    overrides: dict[str, str] | None = None,
) -> dict[str, str]:
    """Derive structured storage paths from Phase 0 PlatformSettings with optional overrides."""
    settings = PlatformSettings.from_env().storage
    project_seg = _safe_project_segment(project_id)
    root = settings.workspace_documents_dir.parent

    defaults = {
        "research_storage_root": str(root),
        "project_storage": str((root / "Projects" / project_seg).resolve()),
        "dataset_storage": str((settings.datasets_dir / project_seg / "raw").resolve()),
        "processed_datasets": str((settings.datasets_dir / project_seg / "processed").resolve()),
        "model_source_code": str((settings.models_dir / project_seg / "src").resolve()),
        "model_cache": str((settings.models_dir / project_seg / "cache").resolve()),
        "checkpoints": str((settings.models_dir / project_seg / "checkpoints").resolve()),
        "experiment_logs": str((settings.experiment_artifacts_dir / project_seg / "logs").resolve()),
        "experiment_artifacts": str((settings.experiment_artifacts_dir / project_seg / "artifacts").resolve()),
        "manuscripts": str((root / "Manuscripts" / project_seg).resolve()),
    }
    for key, val in (overrides or {}).items():
        if key in defaults and val is not None:
            defaults[key] = str(val)
    return defaults


def _nearest_existing_ancestor(path: Path) -> Path | None:
    if path.exists():
        return path
    for parent in path.parents:
        if parent.exists():
            return parent
    return None


def _can_write_directory(path: Path) -> bool:
    if path.exists():
        if not path.is_dir():
            return False
        if not os.access(path, os.W_OK):
            return False
        try:
            with tempfile.NamedTemporaryFile(dir=path, prefix=".td_probe_", delete=True):
                return True
        except OSError:
            return False
    ancestor = _nearest_existing_ancestor(path)
    return bool(ancestor and ancestor.is_dir() and os.access(ancestor, os.W_OK))


def inspect_storage_configuration(
    paths: dict[str, str],
    *,
    project_id: str | None = None,
    other_project_roots: list[str] | None = None,
) -> dict[str, Any]:
    """Read-only inspection of storage paths, permissions, disk capacity, and project isolation."""
    entries: dict[str, dict[str, Any]] = {}
    resolved_paths: dict[str, Path] = {}
    isolation_issues: list[str] = []

    for role in STORAGE_ROLES:
        raw_val = paths.get(role)
        if not raw_val:
            entries[role] = {
                "path": None,
                "safe": False,
                "exists": False,
                "readable": False,
                "writable": False,
                "available_bytes": 0,
                "error": f"Missing path for '{role}'.",
            }
            continue
        try:
            resolved = _check_path_safety(raw_val, label=role)
            resolved_paths[role] = resolved
            exists = resolved.exists()
            is_dir = resolved.is_dir() if exists else False
            readable = bool(is_dir and os.access(resolved, os.R_OK))
            writable = _can_write_directory(resolved)
            usage_target = resolved if exists else _nearest_existing_ancestor(resolved)
            free_bytes = int(shutil.disk_usage(usage_target).free) if usage_target else 0
            entries[role] = {
                "path": str(resolved),
                "safe": True,
                "exists": exists,
                "is_dir": is_dir,
                "readable": readable,
                "writable": writable,
                "available_bytes": free_bytes,
                "error": "Path points to a file instead of a directory." if (exists and not is_dir) else None,
            }
        except StorageSecurityError as exc:
            entries[role] = {
                "path": str(raw_val),
                "safe": False,
                "exists": False,
                "readable": False,
                "writable": False,
                "available_bytes": 0,
                "error": str(exc),
            }

    # Check isolation between this project's paths and other project roots.
    for other_root_str in other_project_roots or []:
        try:
            other_root = Path(other_root_str).expanduser().resolve()
        except OSError:
            continue
        for role, resolved in resolved_paths.items():
            if role == "research_storage_root":
                continue
            if resolved == other_root or resolved.is_relative_to(other_root) or other_root.is_relative_to(resolved):
                isolation_issues.append(
                    f"Storage path '{role}' ({resolved}) overlaps with another project's storage ({other_root})."
                )

    return {
        "project_id": project_id,
        "isolated": len(isolation_issues) == 0,
        "isolation_issues": isolation_issues,
        "paths": entries,
    }
