"""Immutable workspace versioning, diff comparison, and non-destructive restoration."""

from __future__ import annotations

import difflib
from typing import Any

from execution.code_workspace.file_manager import WorkspaceFileManager
from execution.code_workspace.workspace_manifest import build_workspace_manifest


class WorkspaceVersionManager:
    """Computes diffs and constructs immutable snapshots for workspace revisions."""

    @staticmethod
    def snapshot_files(file_manager: WorkspaceFileManager) -> dict[str, str]:
        return file_manager.read_all_text_files()

    @staticmethod
    def build_revision(
        *,
        code_project_id: str,
        owner_id: str,
        project_id: str,
        version_number: int,
        parent_version_number: int | None,
        files_snapshot: dict[str, str],
        change_summary: str,
    ) -> dict[str, Any]:
        manifest = build_workspace_manifest(
            code_project_id=code_project_id,
            version_number=version_number,
            parent_version_number=parent_version_number,
            owner_id=owner_id,
            project_id=project_id,
            files_map=files_snapshot,
            change_summary=change_summary,
        )
        return {
            "version_number": version_number,
            "parent_version_number": parent_version_number,
            "files_snapshot": dict(files_snapshot),
            "manifest": manifest,
            "change_summary": change_summary,
        }

    @staticmethod
    def compare_snapshots(base_files: dict[str, str], target_files: dict[str, str]) -> dict[str, Any]:
        all_paths = sorted(set(base_files) | set(target_files))
        diffs: list[dict[str, Any]] = []
        changed_count = 0
        for rel in all_paths:
            old_text = base_files.get(rel)
            new_text = target_files.get(rel)
            if old_text == new_text:
                continue
            changed_count += 1
            if old_text is None:
                change_type = "added"
            elif new_text is None:
                change_type = "deleted"
            else:
                change_type = "modified"
            unified = "\n".join(
                difflib.unified_diff(
                    (old_text or "").splitlines(),
                    (new_text or "").splitlines(),
                    fromfile=f"a/{rel}",
                    tofile=f"b/{rel}",
                    lineterm="",
                )
            )
            diffs.append({"file": rel, "change_type": change_type, "diff": unified})
        return {"changed_files": changed_count, "diffs": diffs}

    @staticmethod
    def apply_snapshot_to_workspace(
        file_manager: WorkspaceFileManager,
        target_snapshot: dict[str, str],
    ) -> None:
        current = set(file_manager.read_all_text_files().keys())
        desired = set(target_snapshot.keys())
        for removed in current - desired:
            file_manager.delete_file(removed)
        file_manager.write_project_files(target_snapshot)
