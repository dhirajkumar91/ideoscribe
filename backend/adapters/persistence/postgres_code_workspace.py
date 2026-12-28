"""Owner-scoped PostgreSQL repository for Phase 5 code projects, versions, and file metadata."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from database.models.research_code_workspace import (
    CodeGenerationVersion,
    CodeWorkspaceFile,
    ResearchCodeProject,
)
from database.models.research_dataset import DatasetSplit, DatasetVersion
from database.models.research_lifecycle import ResearchMethodology
from database.models.research_model_design import ModelArchitectureVersion, ModelDesign
from database.models.research_workspace import ResearchProject
from database.session import SessionLocal


def _uuid(value: str | UUID) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _maybe_uuid(value: str | UUID | None) -> UUID | None:
    if not value:
        return None
    try:
        return _uuid(value)
    except ValueError:
        return None


def _code_project_payload(row: ResearchCodeProject) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "model_design_id": str(row.model_design_id),
        "architecture_version_id": str(row.architecture_version_id) if row.architecture_version_id else None,
        "dataset_version_id": str(row.dataset_version_id) if row.dataset_version_id else None,
        "methodology_id": str(row.methodology_id),
        "research_gap_id": str(row.research_gap_id) if row.research_gap_id else None,
        "finalized_snapshot_id": str(row.finalized_snapshot_id) if row.finalized_snapshot_id else None,
        "snapshot_digest": row.snapshot_digest,
        "development_workspace_id": str(row.development_workspace_id) if row.development_workspace_id else None,
        "name": row.name,
        "framework": row.framework,
        "storage_uri": row.storage_uri,
        "current_version_number": row.current_version_number,
        "validation_status": row.validation_status,
        "validation_report": row.validation_report or {},
        "review_status": row.review_status,
        "review_notes": row.review_notes,
        "metadata": row.metadata_json or {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _version_payload(row: CodeGenerationVersion) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "code_project_id": str(row.code_project_id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "version_number": row.version_number,
        "parent_version_id": str(row.parent_version_id) if row.parent_version_id else None,
        "status": row.status,
        "is_approved": bool(row.is_approved),
        "manifest": row.manifest or {},
        "files_snapshot": row.files_snapshot or {},
        "validation_report": row.validation_report or {},
        "repair_proposal": row.repair_proposal or {},
        "change_summary": row.change_summary,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


class PostgresCodeWorkspaceRepository:
    def __init__(self, session_factory: Callable[[], Session] | None = None) -> None:
        self._session_factory = session_factory or SessionLocal

    def resolve_project(self, owner_id: str, project_id_or_external: str) -> dict[str, Any] | None:
        with self._session_factory() as session:
            candidate_uuid = _maybe_uuid(project_id_or_external)
            if candidate_uuid is not None:
                stmt = select(ResearchProject).where(
                    ResearchProject.owner_id == owner_id,
                    or_(
                        ResearchProject.id == candidate_uuid,
                        ResearchProject.external_id == project_id_or_external,
                    ),
                )
            else:
                stmt = select(ResearchProject).where(
                    ResearchProject.owner_id == owner_id,
                    ResearchProject.external_id == project_id_or_external,
                )
            row = session.scalar(stmt)
            if row is None:
                return None
            return {"id": str(row.id), "owner_id": row.owner_id, "external_id": row.external_id, "name": row.name}

    def get_model_design(self, owner_id: str, model_design_id: str) -> dict[str, Any] | None:
        did = _maybe_uuid(model_design_id)
        if did is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ModelDesign).where(
                    ModelDesign.owner_id == owner_id,
                    ModelDesign.id == did,
                )
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "project_id": str(row.project_id),
                "owner_id": row.owner_id,
                "methodology_id": str(row.methodology_id),
                "dataset_version_id": str(row.dataset_version_id) if row.dataset_version_id else None,
                "model_name": row.model_name,
                "framework": row.framework,
                "strategy": row.strategy,
                "architecture_spec": row.architecture_spec or {},
                "validation_report": row.validation_report or {},
                "review_status": row.review_status,
            }

    def get_latest_architecture_version(self, owner_id: str, model_design_id: str) -> dict[str, Any] | None:
        did = _maybe_uuid(model_design_id)
        if did is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ModelArchitectureVersion)
                .where(
                    ModelArchitectureVersion.owner_id == owner_id,
                    ModelArchitectureVersion.model_design_id == did,
                )
                .order_by(desc(ModelArchitectureVersion.version_number))
                .limit(1)
            )
            return {"id": str(row.id), "version_number": row.version_number} if row else None

    def get_methodology(self, owner_id: str, methodology_id: str) -> dict[str, Any] | None:
        mid = _maybe_uuid(methodology_id)
        if mid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ResearchMethodology).where(
                    ResearchMethodology.owner_id == owner_id,
                    ResearchMethodology.id == mid,
                )
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "project_id": str(row.project_id),
                "hyperparameters": row.hyperparameters or {},
                "evaluation_metrics": row.evaluation_metrics or [],
                "data_preprocessing": row.data_preprocessing,
                "baseline_methods": row.baseline_methods or [],
                "ablation_studies": row.ablation_studies or [],
            }

    def get_dataset_version(self, owner_id: str, version_id: str) -> dict[str, Any] | None:
        vid = _maybe_uuid(version_id)
        if vid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(DatasetVersion).where(
                    DatasetVersion.owner_id == owner_id,
                    DatasetVersion.id == vid,
                )
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "project_id": str(row.project_id),
                "owner_id": row.owner_id,
                "storage_uri": row.storage_uri,
                "sha256": row.sha256,
            }

    def get_dataset_split(self, owner_id: str, split_id: str) -> dict[str, Any] | None:
        sid = _maybe_uuid(split_id)
        if sid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(DatasetSplit).where(
                    DatasetSplit.owner_id == owner_id,
                    DatasetSplit.id == sid,
                )
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "version_id": str(row.version_id),
                "project_id": str(row.project_id),
                "status": row.status,
                "random_seed": row.random_seed,
                "split_assignments": row.split_assignments or {},
            }

    def get_latest_approved_split(self, owner_id: str, version_id: str) -> dict[str, Any] | None:
        vid = _maybe_uuid(version_id)
        if vid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(DatasetSplit)
                .where(
                    DatasetSplit.owner_id == owner_id,
                    DatasetSplit.version_id == vid,
                    DatasetSplit.status == "approved",
                )
                .order_by(desc(DatasetSplit.created_at))
                .limit(1)
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "version_id": str(row.version_id),
                "project_id": str(row.project_id),
                "status": row.status,
                "random_seed": row.random_seed,
                "split_assignments": row.split_assignments or {},
            }

    def create_code_project_with_version(
        self,
        *,
        project_data: dict[str, Any],
        version_data: dict[str, Any],
        file_entries: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                from database.models.research_model_design import ModelDesign as _MD

                md_row = session.get(_MD, _uuid(project_data["model_design_id"]))
                cp = ResearchCodeProject(
                    id=_uuid(project_data["id"]),
                    owner_id=project_data["owner_id"],
                    project_id=_uuid(project_data["project_id"]),
                    model_design_id=_uuid(project_data["model_design_id"]),
                    architecture_version_id=_maybe_uuid(project_data.get("architecture_version_id")),
                    dataset_version_id=_maybe_uuid(project_data.get("dataset_version_id")),
                    methodology_id=_uuid(project_data["methodology_id"]),
                    research_gap_id=_maybe_uuid(project_data.get("research_gap_id")) or (md_row.research_gap_id if md_row else None),
                    finalized_snapshot_id=_maybe_uuid(project_data.get("finalized_snapshot_id")) or (md_row.finalized_snapshot_id if md_row else None),
                    snapshot_digest=project_data.get("snapshot_digest") or (md_row.snapshot_digest if md_row else None),
                    development_workspace_id=_maybe_uuid(project_data.get("development_workspace_id")) or (md_row.development_workspace_id if md_row else None),
                    name=project_data["name"],
                    framework=project_data["framework"],
                    storage_uri=project_data["storage_uri"],
                    current_version_number=1,
                    validation_status=project_data["validation_status"],
                    validation_report=dict(project_data["validation_report"]),
                    review_status=project_data["review_status"],
                    metadata_json=dict(project_data.get("metadata") or {}),
                )
                session.add(cp)
                session.flush()

                ver = CodeGenerationVersion(
                    code_project_id=cp.id,
                    project_id=cp.project_id,
                    owner_id=cp.owner_id,
                    version_number=version_data["version_number"],
                    parent_version_id=None,
                    status="committed",
                    is_approved=bool(version_data.get("is_approved", False)),
                    manifest=dict(version_data["manifest"]),
                    files_snapshot=dict(version_data["files_snapshot"]),
                    validation_report=dict(version_data["validation_report"]),
                    change_summary=version_data["change_summary"][:500],
                )
                session.add(ver)

                for entry in file_entries:
                    session.add(
                        CodeWorkspaceFile(
                            code_project_id=cp.id,
                            project_id=cp.project_id,
                            owner_id=cp.owner_id,
                            relative_path=entry["relative_path"],
                            sha256=entry["sha256"],
                            size_bytes=entry["size_bytes"],
                        )
                    )
                session.flush()
                return {
                    "code_project": _code_project_payload(cp),
                    "version": _version_payload(ver),
                }

    def list_code_projects(self, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ResearchCodeProject)
                .where(
                    ResearchCodeProject.owner_id == owner_id,
                    ResearchCodeProject.project_id == _uuid(project_id),
                )
                .order_by(desc(ResearchCodeProject.updated_at))
            ).all()
            return [_code_project_payload(row) for row in rows]

    def get_code_project(self, owner_id: str, code_project_id: str) -> dict[str, Any] | None:
        cpid = _maybe_uuid(code_project_id)
        if cpid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ResearchCodeProject).where(
                    ResearchCodeProject.owner_id == owner_id,
                    ResearchCodeProject.id == cpid,
                )
            )
            return _code_project_payload(row) if row else None

    def append_version(
        self,
        *,
        owner_id: str,
        code_project_id: str,
        version_number: int,
        manifest: dict[str, Any],
        files_snapshot: dict[str, str],
        validation_status: str,
        validation_report: dict[str, Any],
        change_summary: str,
        file_entries: list[dict[str, Any]],
        proposal_only: bool = False,
        repair_proposal: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        cpid = _uuid(code_project_id)
        with self._session_factory() as session:
            with session.begin():
                cp = session.scalar(
                    select(ResearchCodeProject).where(
                        ResearchCodeProject.owner_id == owner_id,
                        ResearchCodeProject.id == cpid,
                    )
                )
                if cp is None:
                    raise ValueError("Code project not found")
                latest_ver = session.scalar(
                    select(CodeGenerationVersion)
                    .where(CodeGenerationVersion.code_project_id == cp.id)
                    .order_by(desc(CodeGenerationVersion.version_number))
                    .limit(1)
                )
                next_num = max(version_number, (latest_ver.version_number + 1) if latest_ver else 1)

                ver = CodeGenerationVersion(
                    code_project_id=cp.id,
                    project_id=cp.project_id,
                    owner_id=cp.owner_id,
                    version_number=next_num,
                    parent_version_id=latest_ver.id if latest_ver else None,
                    status="proposed_repair" if proposal_only else "committed",
                    is_approved=False,
                    manifest=dict(manifest),
                    files_snapshot=dict(files_snapshot),
                    validation_report=dict(validation_report),
                    repair_proposal=dict(repair_proposal or {}),
                    change_summary=change_summary[:500],
                )
                session.add(ver)

                if not proposal_only:
                    cp.current_version_number = next_num
                    cp.validation_status = validation_status
                    cp.validation_report = dict(validation_report)
                    cp.review_status = "proposed"
                    cp.updated_at = datetime.now(timezone.utc)

                    # Replace active workspace file index
                    existing_files = session.scalars(
                        select(CodeWorkspaceFile).where(CodeWorkspaceFile.code_project_id == cp.id)
                    ).all()
                    for ef in existing_files:
                        session.delete(ef)
                    session.flush()
                    for entry in file_entries:
                        session.add(
                            CodeWorkspaceFile(
                                code_project_id=cp.id,
                                project_id=cp.project_id,
                                owner_id=cp.owner_id,
                                relative_path=entry["relative_path"],
                                sha256=entry["sha256"],
                                size_bytes=entry["size_bytes"],
                            )
                        )
                session.flush()
                return _version_payload(ver)

    def update_validation(
        self,
        *,
        owner_id: str,
        code_project_id: str,
        validation_status: str,
        validation_report: dict[str, Any],
    ) -> None:
        with self._session_factory() as session:
            with session.begin():
                cp = session.scalar(
                    select(ResearchCodeProject).where(
                        ResearchCodeProject.owner_id == owner_id,
                        ResearchCodeProject.id == _uuid(code_project_id),
                    )
                )
                if cp:
                    cp.validation_status = validation_status
                    cp.validation_report = dict(validation_report)
                    cp.updated_at = datetime.now(timezone.utc)

    def list_versions(self, owner_id: str, code_project_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(CodeGenerationVersion)
                .where(
                    CodeGenerationVersion.owner_id == owner_id,
                    CodeGenerationVersion.code_project_id == _uuid(code_project_id),
                )
                .order_by(CodeGenerationVersion.version_number)
            ).all()
            return [_version_payload(row) for row in rows]

    def get_version(self, owner_id: str, code_project_id: str, version_id: str) -> dict[str, Any] | None:
        vid = _maybe_uuid(version_id)
        if vid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(CodeGenerationVersion).where(
                    CodeGenerationVersion.owner_id == owner_id,
                    CodeGenerationVersion.code_project_id == _uuid(code_project_id),
                    CodeGenerationVersion.id == vid,
                )
            )
            return _version_payload(row) if row else None

    def approve_code_project(
        self,
        *,
        owner_id: str,
        code_project_id: str,
        review_notes: str = "",
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                cp = session.scalar(
                    select(ResearchCodeProject).where(
                        ResearchCodeProject.owner_id == owner_id,
                        ResearchCodeProject.id == _uuid(code_project_id),
                    )
                )
                if cp is None:
                    raise ValueError("Code project not found")
                cp.review_status = "approved"
                cp.review_notes = review_notes[:2000]
                cp.updated_at = datetime.now(timezone.utc)
                ver = session.scalar(
                    select(CodeGenerationVersion).where(
                        CodeGenerationVersion.code_project_id == cp.id,
                        CodeGenerationVersion.version_number == cp.current_version_number,
                    )
                )
                if ver:
                    ver.is_approved = True
                session.flush()
                return _code_project_payload(cp)
