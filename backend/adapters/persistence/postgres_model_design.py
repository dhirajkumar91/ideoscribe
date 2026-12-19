"""Owner-scoped PostgreSQL repository for Phase 4 Model Designs and Architecture Versions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from database.models.research_dataset import DatasetInspectionReport, DatasetVersion
from database.models.research_environment import ResearchEnvironment
from database.models.research_lifecycle import (
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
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


def _design_payload(row: ModelDesign) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "hypothesis_id": str(row.hypothesis_id),
        "solution_design_id": str(row.solution_design_id),
        "methodology_id": str(row.methodology_id),
        "dataset_version_id": str(row.dataset_version_id) if row.dataset_version_id else None,
        "environment_id": str(row.environment_id) if row.environment_id else None,
        "research_gap_id": str(row.research_gap_id) if row.research_gap_id else None,
        "finalized_snapshot_id": str(row.finalized_snapshot_id) if row.finalized_snapshot_id else None,
        "snapshot_digest": row.snapshot_digest,
        "development_workspace_id": str(row.development_workspace_id) if row.development_workspace_id else None,
        "model_name": row.model_name,
        "strategy": row.strategy,
        "framework": row.framework,
        "architecture_spec": row.architecture_spec or {},
        "validation_report": row.validation_report or {},
        "estimated_resources": row.estimated_resources or {},
        "review_status": row.review_status,
        "review_notes": row.review_notes,
        "version_number": row.version_number,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _arch_version_payload(row: ModelArchitectureVersion) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "model_design_id": str(row.model_design_id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "parent_version_id": str(row.parent_version_id) if row.parent_version_id else None,
        "version_number": row.version_number,
        "strategy": row.strategy,
        "framework": row.framework,
        "architecture_spec": row.architecture_spec or {},
        "validation_report": row.validation_report or {},
        "estimated_resources": row.estimated_resources or {},
        "review_status": row.review_status,
        "change_summary": row.change_summary,
        "is_locked": bool(row.is_locked),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


class PostgresModelDesignRepository:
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

    def get_hypothesis(self, owner_id: str, hypothesis_id: str) -> dict[str, Any] | None:
        hid = _maybe_uuid(hypothesis_id)
        if hid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ResearchHypothesis).where(
                    ResearchHypothesis.owner_id == owner_id,
                    ResearchHypothesis.id == hid,
                )
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "project_id": str(row.project_id),
                "owner_id": row.owner_id,
                "hypothesis_statement": row.hypothesis_statement,
                "status": row.status,
            }

    def get_solution_design(self, owner_id: str, solution_id: str) -> dict[str, Any] | None:
        sid = _maybe_uuid(solution_id)
        if sid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(SolutionDesign).where(
                    SolutionDesign.owner_id == owner_id,
                    SolutionDesign.id == sid,
                )
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "project_id": str(row.project_id),
                "owner_id": row.owner_id,
                "hypothesis_id": str(row.hypothesis_id),
                "model_strategy": row.model_strategy,
                "proposed_approach": row.proposed_approach,
                "technical_reasoning": row.technical_reasoning,
                "status": row.status,
            }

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
                "solution_design_id": str(row.solution_design_id),
                "version": row.version,
                "evaluation_metrics": row.evaluation_metrics or [],
                "dataset_split_strategy": row.dataset_split_strategy,
            }

    def get_methodology_for_solution(self, owner_id: str, solution_id: str) -> dict[str, Any] | None:
        sid = _maybe_uuid(solution_id)
        if sid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ResearchMethodology).where(
                    ResearchMethodology.owner_id == owner_id,
                    ResearchMethodology.solution_design_id == sid,
                )
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "project_id": str(row.project_id),
                "owner_id": row.owner_id,
                "solution_design_id": str(row.solution_design_id),
                "version": row.version,
                "evaluation_metrics": row.evaluation_metrics or [],
                "dataset_split_strategy": row.dataset_split_strategy,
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
            return {"id": str(row.id), "project_id": str(row.project_id), "owner_id": row.owner_id}

    def get_dataset_inspection(self, owner_id: str, version_id: str) -> dict[str, Any] | None:
        vid = _maybe_uuid(version_id)
        if vid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(DatasetInspectionReport)
                .where(
                    DatasetInspectionReport.owner_id == owner_id,
                    DatasetInspectionReport.version_id == vid,
                )
                .order_by(desc(DatasetInspectionReport.created_at))
                .limit(1)
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "measured_facts": row.measured_facts or {},
                "validation_status": row.validation_status,
            }

    def get_environment(self, owner_id: str, environment_id: str) -> dict[str, Any] | None:
        eid = _maybe_uuid(environment_id)
        if eid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ResearchEnvironment).where(
                    ResearchEnvironment.owner_id == owner_id,
                    ResearchEnvironment.id == eid,
                )
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "device_type": row.device_type,
                "framework": row.framework,
                "validation_report": row.validation_report or {},
            }

    def create_model_design_with_version(
        self,
        *,
        design_data: dict[str, Any],
        change_summary: str,
    ) -> dict[str, Any]:
        spec = dict(design_data["architecture_spec"])
        with self._session_factory() as session:
            with session.begin():
                meth_uuid = _uuid(design_data["methodology_id"])
                meth_row = session.get(ResearchMethodology, meth_uuid)
                sol_uuid = _uuid(design_data["solution_design_id"])
                sol_row = session.get(SolutionDesign, sol_uuid)
                hyp_uuid = _uuid(design_data["hypothesis_id"])
                hyp_row = session.get(ResearchHypothesis, hyp_uuid)
                gap_uuid = _maybe_uuid(design_data.get("research_gap_id")) or (meth_row.research_gap_id if meth_row else None) or (sol_row.research_gap_id if sol_row else None) or (hyp_row.research_gap_id if hyp_row else None)
                snap_uuid = _maybe_uuid(design_data.get("finalized_snapshot_id")) or (meth_row.finalized_snapshot_id if meth_row else None) or (sol_row.finalized_snapshot_id if sol_row else None) or (hyp_row.finalized_snapshot_id if hyp_row else None)
                digest = design_data.get("snapshot_digest") or (meth_row.snapshot_digest if meth_row else None) or (sol_row.snapshot_digest if sol_row else None) or (hyp_row.snapshot_digest if hyp_row else None)
                dev_ws_uuid = _maybe_uuid(design_data.get("development_workspace_id")) or (meth_row.development_workspace_id if meth_row else None) or (sol_row.development_workspace_id if sol_row else None) or (hyp_row.development_workspace_id if hyp_row else None)
                row = ModelDesign(
                    id=_uuid(design_data["id"]),
                    project_id=_uuid(design_data["project_id"]),
                    owner_id=design_data["owner_id"],
                    hypothesis_id=hyp_uuid,
                    solution_design_id=sol_uuid,
                    methodology_id=meth_uuid,
                    dataset_version_id=_maybe_uuid(design_data.get("dataset_version_id")),
                    environment_id=_maybe_uuid(design_data.get("environment_id")),
                    research_gap_id=gap_uuid,
                    finalized_snapshot_id=snap_uuid,
                    snapshot_digest=digest,
                    development_workspace_id=dev_ws_uuid,
                    model_name=design_data["model_name"],
                    strategy=design_data["strategy"],
                    pretrained_justification=str(spec.get("pretrained_justification") or ""),
                    framework=design_data["framework"],
                    architecture_spec=spec,
                    validation_report=dict(design_data.get("validation_report") or {}),
                    estimated_resources=dict(design_data.get("estimated_resources") or {}),
                    review_status=design_data.get("review_status", "proposed"),
                    version_number=1,
                )
                session.add(row)
                session.flush()

                ver = ModelArchitectureVersion(
                    model_design_id=row.id,
                    project_id=row.project_id,
                    owner_id=row.owner_id,
                    parent_version_id=None,
                    version_number=1,
                    strategy=row.strategy,
                    framework=row.framework,
                    architecture_spec=spec,
                    validation_report=dict(row.validation_report),
                    estimated_resources=dict(row.estimated_resources),
                    review_status=row.review_status,
                    change_summary=change_summary[:500],
                    is_locked=True,
                )
                session.add(ver)
                session.flush()
                return _design_payload(row)

    def create_model_designs_batch(
        self,
        *,
        items: list[dict[str, Any]],
        change_summary: str,
    ) -> list[dict[str, Any]]:
        """Persist multiple candidate ModelDesigns and v1 versions in one atomic transaction."""
        if not items:
            return []
        saved_results: list[dict[str, Any]] = []
        with self._session_factory() as session:
            with session.begin():
                for design_data in items:
                    spec = dict(design_data["architecture_spec"])
                    meth_uuid = _uuid(design_data["methodology_id"])
                    meth_row = session.get(ResearchMethodology, meth_uuid)
                    sol_uuid = _uuid(design_data["solution_design_id"])
                    sol_row = session.get(SolutionDesign, sol_uuid)
                    hyp_uuid = _uuid(design_data["hypothesis_id"])
                    hyp_row = session.get(ResearchHypothesis, hyp_uuid)
                    gap_uuid = _maybe_uuid(design_data.get("research_gap_id")) or (meth_row.research_gap_id if meth_row else None) or (sol_row.research_gap_id if sol_row else None) or (hyp_row.research_gap_id if hyp_row else None)
                    snap_uuid = _maybe_uuid(design_data.get("finalized_snapshot_id")) or (meth_row.finalized_snapshot_id if meth_row else None) or (sol_row.finalized_snapshot_id if sol_row else None) or (hyp_row.finalized_snapshot_id if hyp_row else None)
                    digest = design_data.get("snapshot_digest") or (meth_row.snapshot_digest if meth_row else None) or (sol_row.snapshot_digest if sol_row else None) or (hyp_row.snapshot_digest if hyp_row else None)
                    dev_ws_uuid = _maybe_uuid(design_data.get("development_workspace_id")) or (meth_row.development_workspace_id if meth_row else None) or (sol_row.development_workspace_id if sol_row else None) or (hyp_row.development_workspace_id if hyp_row else None)
                    row = ModelDesign(
                        id=_uuid(design_data["id"]),
                        project_id=_uuid(design_data["project_id"]),
                        owner_id=design_data["owner_id"],
                        hypothesis_id=hyp_uuid,
                        solution_design_id=sol_uuid,
                        methodology_id=meth_uuid,
                        dataset_version_id=_maybe_uuid(design_data.get("dataset_version_id")),
                        environment_id=_maybe_uuid(design_data.get("environment_id")),
                        research_gap_id=gap_uuid,
                        finalized_snapshot_id=snap_uuid,
                        snapshot_digest=digest,
                        development_workspace_id=dev_ws_uuid,
                        model_name=design_data["model_name"],
                        strategy=design_data["strategy"],
                        pretrained_justification=str(spec.get("pretrained_justification") or ""),
                        framework=design_data["framework"],
                        architecture_spec=spec,
                        validation_report=dict(design_data.get("validation_report") or {}),
                        estimated_resources=dict(design_data.get("estimated_resources") or {}),
                        review_status=design_data.get("review_status", "proposed"),
                        version_number=1,
                    )
                    session.add(row)
                    session.flush()
                    ver = ModelArchitectureVersion(
                        model_design_id=row.id,
                        project_id=row.project_id,
                        owner_id=row.owner_id,
                        parent_version_id=None,
                        version_number=1,
                        strategy=row.strategy,
                        framework=row.framework,
                        architecture_spec=spec,
                        validation_report=dict(row.validation_report),
                        estimated_resources=dict(row.estimated_resources),
                        review_status=row.review_status,
                        change_summary=change_summary[:500],
                        is_locked=True,
                    )
                    session.add(ver)
                    session.flush()
                    saved_results.append({**_design_payload(row), "latest_version_id": str(ver.id)})
        return saved_results

    def append_architecture_version(
        self,
        *,
        owner_id: str,
        model_design_id: str,
        new_spec: dict[str, Any],
        strategy: str,
        framework: str,
        model_name: str,
        validation_report: dict[str, Any],
        estimated_resources: dict[str, Any],
        change_summary: str,
    ) -> dict[str, Any] | None:
        did = _maybe_uuid(model_design_id)
        if did is None:
            return None
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ModelDesign).where(
                        ModelDesign.owner_id == owner_id,
                        ModelDesign.id == did,
                    )
                )
                if row is None:
                    return None
                prev_ver = session.scalar(
                    select(ModelArchitectureVersion)
                    .where(
                        ModelArchitectureVersion.model_design_id == row.id,
                        ModelArchitectureVersion.version_number == row.version_number,
                    )
                    .limit(1)
                )
                next_ver_num = row.version_number + 1
                row.model_name = model_name
                row.strategy = strategy
                row.pretrained_justification = str(new_spec.get("pretrained_justification") or "")
                row.framework = framework
                row.architecture_spec = dict(new_spec)
                row.validation_report = dict(validation_report)
                row.estimated_resources = dict(estimated_resources)
                row.version_number = next_ver_num
                row.review_status = "proposed"
                row.updated_at = datetime.now(timezone.utc)
                session.flush()

                ver = ModelArchitectureVersion(
                    model_design_id=row.id,
                    project_id=row.project_id,
                    owner_id=row.owner_id,
                    parent_version_id=prev_ver.id if prev_ver else None,
                    version_number=next_ver_num,
                    strategy=strategy,
                    framework=framework,
                    architecture_spec=dict(new_spec),
                    validation_report=dict(validation_report),
                    estimated_resources=dict(estimated_resources),
                    review_status="proposed",
                    change_summary=change_summary[:500],
                    is_locked=True,
                )
                session.add(ver)
                session.flush()
                return _design_payload(row)

    def list_model_designs(self, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ModelDesign)
                .where(
                    ModelDesign.owner_id == owner_id,
                    ModelDesign.project_id == _uuid(project_id),
                )
                .order_by(desc(ModelDesign.updated_at))
            ).all()
            return [_design_payload(row) for row in rows]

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
            return _design_payload(row) if row else None

    def update_validation_report(
        self,
        owner_id: str,
        model_design_id: str,
        *,
        validation_report: dict[str, Any],
        estimated_resources: dict[str, Any],
    ) -> dict[str, Any] | None:
        did = _maybe_uuid(model_design_id)
        if did is None:
            return None
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ModelDesign).where(
                        ModelDesign.owner_id == owner_id,
                        ModelDesign.id == did,
                    )
                )
                if row is None:
                    return None
                row.validation_report = dict(validation_report)
                row.estimated_resources = dict(estimated_resources)
                row.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _design_payload(row)

    def update_review_status(
        self,
        owner_id: str,
        model_design_id: str,
        *,
        review_status: str,
        review_notes: str = "",
    ) -> dict[str, Any] | None:
        did = _maybe_uuid(model_design_id)
        if did is None:
            return None
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ModelDesign).where(
                        ModelDesign.owner_id == owner_id,
                        ModelDesign.id == did,
                    )
                )
                if row is None:
                    return None
                row.review_status = review_status
                row.review_notes = review_notes[:2000]
                row.updated_at = datetime.now(timezone.utc)
                ver = session.scalar(
                    select(ModelArchitectureVersion).where(
                        ModelArchitectureVersion.model_design_id == row.id,
                        ModelArchitectureVersion.version_number == row.version_number,
                    )
                )
                if ver is not None:
                    ver.review_status = review_status
                    if review_status == "approved":
                        ver.is_locked = True
                session.flush()
                return _design_payload(row)

    def list_versions(self, owner_id: str, model_design_id: str) -> list[dict[str, Any]]:
        did = _maybe_uuid(model_design_id)
        if did is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(ModelArchitectureVersion)
                .where(
                    ModelArchitectureVersion.owner_id == owner_id,
                    ModelArchitectureVersion.model_design_id == did,
                )
                .order_by(ModelArchitectureVersion.version_number)
            ).all()
            return [_arch_version_payload(row) for row in rows]
