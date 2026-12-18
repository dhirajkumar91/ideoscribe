"""Owner-scoped PostgreSQL persistence for Phase 3 Dataset Intelligence tables."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from database.models.research_dataset import (
    DatasetInspectionReport,
    DatasetSplit,
    DatasetVersion,
    MethodologyDatasetLink,
    ResearchDataset,
)
from database.models.research_lifecycle import ResearchMethodology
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


def _dataset_payload(row: ResearchDataset) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "name": row.name,
        "description": row.description,
        "domain_id": row.domain_id,
        "format_name": row.format_name,
        "latest_version_id": str(row.latest_version_id) if row.latest_version_id else None,
        "metadata": row.metadata_json or {},
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _version_payload(row: DatasetVersion) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "dataset_id": str(row.dataset_id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "version_number": row.version_number,
        "parent_version_id": str(row.parent_version_id) if row.parent_version_id else None,
        "storage_uri": row.storage_uri,
        "relative_path": row.relative_path,
        "filename": row.filename,
        "sha256": row.sha256,
        "size_bytes": int(row.size_bytes),
        "file_count": row.file_count,
        "manifest": row.manifest or {},
        "schema_summary": row.schema_summary or {},
        "inspection_report_id": str(row.inspection_report_id) if row.inspection_report_id else None,
        "status": row.status,
        "is_locked": bool(row.is_locked),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _inspection_payload(row: DatasetInspectionReport) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "dataset_id": str(row.dataset_id),
        "version_id": str(row.version_id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "domain_id": row.domain_id,
        "detected_format": row.detected_format,
        "measured_facts": row.measured_facts or {},
        "inferred_suggestions": row.inferred_suggestions or {},
        "validation_status": row.validation_status,
        "validation_report": row.validation_report or {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _split_payload(row: DatasetSplit) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "dataset_id": str(row.dataset_id),
        "version_id": str(row.version_id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "name": row.name,
        "strategy": row.strategy,
        "random_seed": row.random_seed,
        "split_ratios": row.split_ratios or {},
        "grouping_column": row.grouping_column,
        "stratification_column": row.stratification_column,
        "record_counts": row.record_counts or {},
        "split_assignments": row.split_assignments or {},
        "leakage_check_passed": bool(row.leakage_check_passed),
        "status": row.status,
        "approved_by": row.approved_by,
        "approved_at": row.approved_at.isoformat() if row.approved_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


class PostgresDatasetRepository:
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

    def list_project_checksums(self, project_id: str) -> set[str]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(DatasetVersion.sha256).where(DatasetVersion.project_id == _uuid(project_id))
            ).all()
            return set(rows)

    def create_dataset_with_initial_version(
        self,
        *,
        dataset_data: dict[str, Any],
        version_data: dict[str, Any],
        inspection_data: dict[str, Any],
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                ds = ResearchDataset(
                    id=_uuid(dataset_data["id"]),
                    owner_id=dataset_data["owner_id"],
                    project_id=_uuid(dataset_data["project_id"]),
                    name=dataset_data["name"],
                    description=dataset_data["description"],
                    domain_id=dataset_data["domain_id"],
                    format_name=dataset_data["format_name"],
                    metadata_json=dict(dataset_data.get("metadata") or {}),
                )
                session.add(ds)
                session.flush()

                ver = DatasetVersion(
                    id=_uuid(version_data["id"]),
                    dataset_id=ds.id,
                    project_id=ds.project_id,
                    owner_id=ds.owner_id,
                    version_number=version_data["version_number"],
                    parent_version_id=None,
                    storage_uri=version_data["storage_uri"],
                    relative_path=version_data["relative_path"],
                    filename=version_data["filename"],
                    sha256=version_data["sha256"],
                    size_bytes=version_data["size_bytes"],
                    file_count=version_data["file_count"],
                    manifest=dict(version_data["manifest"]),
                    schema_summary=dict(version_data["schema_summary"]),
                    status="ready",
                    is_locked=True,
                )
                session.add(ver)
                session.flush()

                rep = DatasetInspectionReport(
                    dataset_id=ds.id,
                    version_id=ver.id,
                    project_id=ds.project_id,
                    owner_id=ds.owner_id,
                    domain_id=inspection_data["domain_id"],
                    detected_format=inspection_data["detected_format"],
                    measured_facts=dict(inspection_data["measured_facts"]),
                    inferred_suggestions=dict(inspection_data["inferred_suggestions"]),
                    validation_status=inspection_data["validation_status"],
                    validation_report=dict(inspection_data["validation_report"]),
                )
                session.add(rep)
                session.flush()

                ver.inspection_report_id = rep.id
                ds.latest_version_id = ver.id
                session.flush()

                return {
                    "dataset": _dataset_payload(ds),
                    "latest_version": _version_payload(ver),
                    "inspection_report": _inspection_payload(rep),
                }

    def add_version_with_inspection(
        self,
        *,
        dataset_id: str,
        version_data: dict[str, Any],
        inspection_data: dict[str, Any],
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                ds = session.get(ResearchDataset, _uuid(dataset_id))
                if ds is None:
                    raise ValueError("Dataset not found")
                ver = DatasetVersion(
                    id=_uuid(version_data["id"]),
                    dataset_id=ds.id,
                    project_id=ds.project_id,
                    owner_id=ds.owner_id,
                    version_number=version_data["version_number"],
                    parent_version_id=_maybe_uuid(version_data.get("parent_version_id")),
                    storage_uri=version_data["storage_uri"],
                    relative_path=version_data["relative_path"],
                    filename=version_data["filename"],
                    sha256=version_data["sha256"],
                    size_bytes=version_data["size_bytes"],
                    file_count=version_data["file_count"],
                    manifest=dict(version_data["manifest"]),
                    schema_summary=dict(version_data["schema_summary"]),
                    status="ready",
                    is_locked=True,
                )
                session.add(ver)
                session.flush()

                rep = DatasetInspectionReport(
                    dataset_id=ds.id,
                    version_id=ver.id,
                    project_id=ds.project_id,
                    owner_id=ds.owner_id,
                    domain_id=inspection_data["domain_id"],
                    detected_format=inspection_data["detected_format"],
                    measured_facts=dict(inspection_data["measured_facts"]),
                    inferred_suggestions=dict(inspection_data["inferred_suggestions"]),
                    validation_status=inspection_data["validation_status"],
                    validation_report=dict(inspection_data["validation_report"]),
                )
                session.add(rep)
                session.flush()

                ver.inspection_report_id = rep.id
                ds.latest_version_id = ver.id
                ds.updated_at = datetime.now(timezone.utc)
                session.flush()

                return {
                    "version": _version_payload(ver),
                    "inspection_report": _inspection_payload(rep),
                }

    def list_datasets(self, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ResearchDataset)
                .where(
                    ResearchDataset.owner_id == owner_id,
                    ResearchDataset.project_id == _uuid(project_id),
                )
                .order_by(desc(ResearchDataset.created_at))
            ).all()
            return [_dataset_payload(row) for row in rows]

    def get_dataset(self, owner_id: str, dataset_id: str) -> dict[str, Any] | None:
        did = _maybe_uuid(dataset_id)
        if did is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ResearchDataset).where(
                    ResearchDataset.owner_id == owner_id,
                    ResearchDataset.id == did,
                )
            )
            return _dataset_payload(row) if row else None

    def has_approved_splits_or_links(self, dataset_id: str, version_ids: list[str]) -> bool:
        with self._session_factory() as session:
            has_split = session.scalar(
                select(DatasetSplit.id).where(
                    DatasetSplit.dataset_id == _uuid(dataset_id),
                    DatasetSplit.status == "approved",
                ).limit(1)
            )
            if has_split is not None:
                return True
            if version_ids:
                uuids = [_uuid(v) for v in version_ids]
                has_link = session.scalar(
                    select(MethodologyDatasetLink.id).where(
                        MethodologyDatasetLink.dataset_version_id.in_(uuids),
                    ).limit(1)
                )
                if has_link is not None:
                    return True
            return False

    def delete_dataset(self, owner_id: str, dataset_id: str) -> bool:
        did = _maybe_uuid(dataset_id)
        if did is None:
            return False
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ResearchDataset).where(
                        ResearchDataset.owner_id == owner_id,
                        ResearchDataset.id == did,
                    )
                )
                if row is None:
                    return False
                session.delete(row)
                return True

    def list_versions(self, owner_id: str, dataset_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(DatasetVersion)
                .where(
                    DatasetVersion.owner_id == owner_id,
                    DatasetVersion.dataset_id == _uuid(dataset_id),
                )
                .order_by(DatasetVersion.version_number)
            ).all()
            return [_version_payload(row) for row in rows]

    def get_version(self, owner_id: str, version_id: str) -> dict[str, Any] | None:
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
            return _version_payload(row) if row else None

    def save_inspection_report(self, **fields: Any) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                rep = DatasetInspectionReport(
                    dataset_id=_uuid(fields["dataset_id"]),
                    version_id=_uuid(fields["version_id"]),
                    project_id=_uuid(fields["project_id"]),
                    owner_id=fields["owner_id"],
                    domain_id=fields["domain_id"],
                    detected_format=fields["detected_format"],
                    measured_facts=dict(fields["measured_facts"]),
                    inferred_suggestions=dict(fields["inferred_suggestions"]),
                    validation_status=fields["validation_status"],
                    validation_report=dict(fields["validation_report"]),
                )
                session.add(rep)
                session.flush()
                return _inspection_payload(rep)

    def get_latest_inspection(self, owner_id: str, dataset_id: str) -> dict[str, Any] | None:
        with self._session_factory() as session:
            row = session.scalar(
                select(DatasetInspectionReport)
                .where(
                    DatasetInspectionReport.owner_id == owner_id,
                    DatasetInspectionReport.dataset_id == _uuid(dataset_id),
                )
                .order_by(desc(DatasetInspectionReport.created_at))
                .limit(1)
            )
            return _inspection_payload(row) if row else None

    def get_latest_inspection_for_version(self, owner_id: str, version_id: str) -> dict[str, Any] | None:
        with self._session_factory() as session:
            row = session.scalar(
                select(DatasetInspectionReport)
                .where(
                    DatasetInspectionReport.owner_id == owner_id,
                    DatasetInspectionReport.version_id == _uuid(version_id),
                )
                .order_by(desc(DatasetInspectionReport.created_at))
                .limit(1)
            )
            return _inspection_payload(row) if row else None

    def save_split(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = DatasetSplit(
                    dataset_id=_uuid(data["dataset_id"]),
                    version_id=_uuid(data["version_id"]),
                    project_id=_uuid(data["project_id"]),
                    owner_id=data["owner_id"],
                    name=data["name"],
                    strategy=data["strategy"],
                    random_seed=data["random_seed"],
                    split_ratios=dict(data["split_ratios"]),
                    grouping_column=data.get("grouping_column"),
                    stratification_column=data.get("stratification_column"),
                    record_counts=dict(data["record_counts"]),
                    split_assignments=dict(data["split_assignments"]),
                    leakage_check_passed=bool(data["leakage_check_passed"]),
                    status="proposed",
                )
                session.add(row)
                session.flush()
                return _split_payload(row)

    def list_splits(self, owner_id: str, version_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(DatasetSplit)
                .where(
                    DatasetSplit.owner_id == owner_id,
                    DatasetSplit.version_id == _uuid(version_id),
                )
                .order_by(desc(DatasetSplit.created_at))
            ).all()
            return [_split_payload(row) for row in rows]

    def get_split(self, owner_id: str, split_id: str) -> dict[str, Any] | None:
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
            return _split_payload(row) if row else None

    def approve_split(self, owner_id: str, split_id: str) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(DatasetSplit).where(
                        DatasetSplit.owner_id == owner_id,
                        DatasetSplit.id == _uuid(split_id),
                    )
                )
                if row is None:
                    raise ValueError("Split not found")
                row.status = "approved"
                row.approved_by = owner_id
                row.approved_at = datetime.now(timezone.utc)
                session.flush()
                return _split_payload(row)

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
                "owner_id": row.owner_id,
                "version": row.version,
                "dataset_split_strategy": row.dataset_split_strategy,
                "evaluation_metrics": row.evaluation_metrics or [],
                "data_preprocessing": row.data_preprocessing,
            }

    def save_methodology_dataset_link(
        self,
        *,
        methodology_id: str,
        dataset_version_id: str,
        project_id: str,
        owner_id: str,
        compatibility_status: str,
        compatibility_report: dict[str, Any],
        researcher_approved: bool,
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                existing = session.scalar(
                    select(MethodologyDatasetLink).where(
                        MethodologyDatasetLink.methodology_id == _uuid(methodology_id),
                        MethodologyDatasetLink.dataset_version_id == _uuid(dataset_version_id),
                    )
                )
                if existing is not None:
                    existing.compatibility_status = compatibility_status
                    existing.compatibility_report = dict(compatibility_report)
                    existing.researcher_approved = bool(researcher_approved)
                    session.flush()
                    row = existing
                else:
                    row = MethodologyDatasetLink(
                        methodology_id=_uuid(methodology_id),
                        dataset_version_id=_uuid(dataset_version_id),
                        project_id=_uuid(project_id),
                        owner_id=owner_id,
                        compatibility_status=compatibility_status,
                        compatibility_report=dict(compatibility_report),
                        researcher_approved=bool(researcher_approved),
                    )
                    session.add(row)
                    session.flush()
                return {
                    "id": str(row.id),
                    "methodology_id": str(row.methodology_id),
                    "dataset_version_id": str(row.dataset_version_id),
                    "compatibility_status": row.compatibility_status,
                    "researcher_approved": bool(row.researcher_approved),
                }
