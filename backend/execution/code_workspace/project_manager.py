"""High-level project manager coordinating workspace files, versions, and owner isolation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from execution.code_workspace.file_manager import WorkspaceFileManager
from execution.code_workspace.version_manager import WorkspaceVersionManager
from research_core.config import PlatformSettings
from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)


class CodeWorkspaceProjectManager:
    """Manages filesystem code workspaces safely under configured models storage."""

    def __init__(self, workspace_root: Path | None = None) -> None:
        settings = PlatformSettings.from_env().storage
        base = workspace_root if workspace_root is not None else (settings.models_dir / "code_projects")
        self._root = Path(base).expanduser().resolve()
        self._versions = WorkspaceVersionManager()

    @property
    def root(self) -> Path:
        return self._root

    def project_dir(self, *, owner_id: str, project_id: str, code_project_id: str) -> Path:
        ctx = OwnershipContext(owner_id=owner_id, project_id=project_id, scope="project")
        authorize_resource_access(
            ctx,
            ResourceOwnershipRecord(
                resource_id=code_project_id,
                resource_type="model",
                owner_id=owner_id,
                project_id=project_id,
            ),
        )
        return (self._root / owner_id / project_id / code_project_id).resolve()

    def file_manager(self, *, owner_id: str, project_id: str, code_project_id: str) -> WorkspaceFileManager:
        target = self.project_dir(owner_id=owner_id, project_id=project_id, code_project_id=code_project_id)
        return WorkspaceFileManager(target)

    def create_project(
        self,
        *,
        owner_id: str,
        project_id: str,
        code_project_id: str,
        files: dict[str, str],
        change_summary: str = "Initial generated code project v1",
    ) -> dict[str, Any]:
        fm = self.file_manager(owner_id=owner_id, project_id=project_id, code_project_id=code_project_id)
        written = fm.write_project_files(files)
        revision = self._versions.build_revision(
            code_project_id=code_project_id,
            owner_id=owner_id,
            project_id=project_id,
            version_number=1,
            parent_version_number=None,
            files_snapshot=files,
            change_summary=change_summary,
        )
        return {"written_files": written, "revision": revision}

    def list_files(self, *, owner_id: str, project_id: str, code_project_id: str) -> list[dict[str, Any]]:
        return self.file_manager(owner_id=owner_id, project_id=project_id, code_project_id=code_project_id).list_files()

    def read_file(self, *, owner_id: str, project_id: str, code_project_id: str, relative_path: str) -> dict[str, Any]:
        return self.file_manager(owner_id=owner_id, project_id=project_id, code_project_id=code_project_id).read_file(relative_path)

    def write_file_revision(
        self,
        *,
        owner_id: str,
        project_id: str,
        code_project_id: str,
        relative_path: str,
        content: str,
        current_version_number: int,
        change_summary: str,
    ) -> dict[str, Any]:
        fm = self.file_manager(owner_id=owner_id, project_id=project_id, code_project_id=code_project_id)
        updated_meta = fm.write_file(relative_path, content)
        snapshot = self._versions.snapshot_files(fm)
        revision = self._versions.build_revision(
            code_project_id=code_project_id,
            owner_id=owner_id,
            project_id=project_id,
            version_number=current_version_number + 1,
            parent_version_number=current_version_number,
            files_snapshot=snapshot,
            change_summary=change_summary,
        )
        return {"file": updated_meta, "revision": revision}

    def delete_file_revision(
        self,
        *,
        owner_id: str,
        project_id: str,
        code_project_id: str,
        relative_path: str,
        current_version_number: int,
        change_summary: str,
    ) -> dict[str, Any]:
        fm = self.file_manager(owner_id=owner_id, project_id=project_id, code_project_id=code_project_id)
        deleted = fm.delete_file(relative_path)
        if not deleted:
            raise FileNotFoundError(f"Workspace file not found: '{relative_path}'.")
        snapshot = self._versions.snapshot_files(fm)
        revision = self._versions.build_revision(
            code_project_id=code_project_id,
            owner_id=owner_id,
            project_id=project_id,
            version_number=current_version_number + 1,
            parent_version_number=current_version_number,
            files_snapshot=snapshot,
            change_summary=change_summary,
        )
        return {"deleted": relative_path, "revision": revision}

    def restore_version(
        self,
        *,
        owner_id: str,
        project_id: str,
        code_project_id: str,
        target_snapshot: dict[str, str],
        current_version_number: int,
        target_version_number: int,
    ) -> dict[str, Any]:
        fm = self.file_manager(owner_id=owner_id, project_id=project_id, code_project_id=code_project_id)
        self._versions.apply_snapshot_to_workspace(fm, target_snapshot)
        return self._versions.build_revision(
            code_project_id=code_project_id,
            owner_id=owner_id,
            project_id=project_id,
            version_number=current_version_number + 1,
            parent_version_number=current_version_number,
            files_snapshot=target_snapshot,
            change_summary=f"Restored snapshot from version {target_version_number}",
        )

    def compare_versions(self, base_snapshot: dict[str, str], target_snapshot: dict[str, str]) -> dict[str, Any]:
        return self._versions.compare_snapshots(base_snapshot, target_snapshot)
