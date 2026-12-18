"""Execution-sandboxed file management for researcher code workspaces."""

from __future__ import annotations

import hashlib
import os
import posixpath
from pathlib import Path
from typing import Any

from research_core.exceptions import DocumentValidationError
from research_core.storage.base import StorageSecurityError

MAX_WORKSPACE_FILE_BYTES = 2 * 1024 * 1024  # 2 MB per source file
MAX_WORKSPACE_FILES = 250


def normalize_relative_path(raw_path: str) -> str:
    """Validate a project-relative POSIX path, blocking traversal, absolute paths, and nulls."""
    cleaned = str(raw_path or "").replace("\\", "/").strip()
    if not cleaned or "\x00" in cleaned:
        raise StorageSecurityError("Workspace file path cannot be empty or contain null bytes.")
    if cleaned.startswith("/") or ":" in cleaned.split("/")[0]:
        raise StorageSecurityError(f"Absolute workspace file path forbidden: '{raw_path}'.")
    normalized = posixpath.normpath(cleaned)
    parts = normalized.split("/")
    if normalized in {".", ".."} or ".." in parts or any(not p for p in parts):
        raise StorageSecurityError(f"Path traversal forbidden in workspace path: '{raw_path}'.")
    return normalized


def _assert_no_symlink_in_ancestors(target: Path, root: Path) -> None:
    current = target
    while True:
        if current.exists() and current.is_symlink():
            raise StorageSecurityError(f"Symlink escape detected in code workspace: '{current.name}'.")
        if current == root:
            break
        if current == current.parent:
            raise StorageSecurityError("Workspace path escaped project root.")
        current = current.parent


class WorkspaceFileManager:
    """Manages reading, writing, listing, and deleting files inside one project root."""

    def __init__(self, project_root: Path, *, max_file_bytes: int = MAX_WORKSPACE_FILE_BYTES) -> None:
        self._root = Path(project_root).expanduser().resolve()
        self._max_file_bytes = max(1024, int(max_file_bytes))
        self._root.mkdir(parents=True, exist_ok=True)
        if self._root.is_symlink():
            raise StorageSecurityError("Workspace project root cannot be a symlink.")

    @property
    def root(self) -> Path:
        return self._root

    def resolve_safe_path(self, relative_path: str) -> tuple[Path, str]:
        rel = normalize_relative_path(relative_path)
        candidate = self._root / rel
        _assert_no_symlink_in_ancestors(candidate, self._root)
        resolved = candidate.resolve()
        if not resolved.is_relative_to(self._root):
            raise StorageSecurityError(f"Resolved path escapes project workspace: '{relative_path}'.")
        return resolved, rel

    def list_files(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for dirpath, dirnames, filenames in os.walk(self._root, followlinks=False):
            current_dir = Path(dirpath)
            if current_dir.is_symlink():
                raise StorageSecurityError("Symlink directory detected inside workspace.")
            # Skip internal snapshot storage
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(".versions") and not (current_dir / d).is_symlink())
            for fname in sorted(filenames):
                if fname.startswith(".part_"):
                    continue
                fpath = current_dir / fname
                if fpath.is_symlink():
                    raise StorageSecurityError(f"Symlink file detected inside workspace: '{fname}'.")
                rel = fpath.relative_to(self._root).as_posix()
                data = fpath.read_bytes()
                entries.append({
                    "relative_path": rel,
                    "size_bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                })
        return entries

    def read_file(self, relative_path: str) -> dict[str, Any]:
        target, rel = self.resolve_safe_path(relative_path)
        if not target.is_file():
            raise FileNotFoundError(f"Workspace file not found: '{rel}'.")
        data = target.read_bytes()
        if len(data) > self._max_file_bytes:
            raise DocumentValidationError(f"File '{rel}' exceeds max readable size ({self._max_file_bytes} bytes).")
        return {
            "relative_path": rel,
            "content": data.decode("utf-8", errors="replace"),
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    def write_file(self, relative_path: str, content: str) -> dict[str, Any]:
        target, rel = self.resolve_safe_path(relative_path)
        payload = content.encode("utf-8")
        if len(payload) > self._max_file_bytes:
            raise DocumentValidationError(f"File '{rel}' exceeds max writable size ({self._max_file_bytes} bytes).")
        existing_count = len(self.list_files())
        if not target.exists() and existing_count >= MAX_WORKSPACE_FILES:
            raise DocumentValidationError(f"Workspace exceeds maximum allowed file count ({MAX_WORKSPACE_FILES}).")

        target.parent.mkdir(parents=True, exist_ok=True)
        _assert_no_symlink_in_ancestors(target.parent, self._root)
        target.write_bytes(payload)
        return {
            "relative_path": rel,
            "size_bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }

    def delete_file(self, relative_path: str) -> bool:
        target, _rel = self.resolve_safe_path(relative_path)
        if not target.is_file():
            return False
        target.unlink()
        return True

    def write_project_files(self, files: dict[str, str]) -> list[dict[str, Any]]:
        if len(files) > MAX_WORKSPACE_FILES:
            raise DocumentValidationError(f"Generated project exceeds {MAX_WORKSPACE_FILES} file limit.")
        written: list[dict[str, Any]] = []
        for rel_path, body in files.items():
            written.append(self.write_file(rel_path, body))
        return written

    def read_all_text_files(self) -> dict[str, str]:
        snapshot: dict[str, str] = {}
        for entry in self.list_files():
            rel = entry["relative_path"]
            snapshot[rel] = self.read_file(rel)["content"]
        return snapshot
