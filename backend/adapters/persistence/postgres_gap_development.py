"""Owner-scoped PostgreSQL persistence for Verified Research Gap Development Workspaces."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import desc, inspect, or_, select
from sqlalchemy.orm import Session

from adapters.persistence.postgres_code_workspace import (
    _code_project_payload,
    _version_payload as _code_version_payload,
)
from adapters.persistence.postgres_dataset import (
    _dataset_payload,
    _split_payload,
    _version_payload as _dataset_version_payload,
)
from adapters.persistence.postgres_environment import _environment_payload
from adapters.persistence.postgres_evaluation import _eval_payload
from adapters.persistence.postgres_experiment_tracking import (
    _cfg_payload,
    _exp_payload,
    _run_payload,
)
from adapters.persistence.postgres_lifecycle import (
    _hypothesis_payload,
    _methodology_payload,
    _solution_payload,
)
from adapters.persistence.postgres_model_design import _design_payload
from database.models.evaluation import EvaluationMetricResult, ModelEvaluation
from database.models.experiment_tracking import (
    ExperimentConfigVersion,
    ExperimentRun,
    ResearchExperiment,
)
from database.models.gap_development import GapDevelopmentWorkspace
from database.models.gap_investigation import (
    GapFinalizedSnapshot,
    ResearchGap,
    ResearchGapVersion,
)
from database.models.research_code_workspace import CodeGenerationVersion, ResearchCodeProject
from database.models.research_dataset import DatasetSplit, DatasetVersion, ResearchDataset
from database.models.research_environment import ResearchEnvironment
from database.models.research_execution import ExecutionJob
from database.models.research_lifecycle import (
    GapEvidence,
    GapVerificationReport,
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.models.research_model_design import ModelArchitectureVersion, ModelDesign
from database.models.research_workspace import ResearchProject
from database.session import SessionLocal
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.services.gap_development.eligibility import (
    DEVELOPMENT_STAGES,
    STAGE_SEQUENCE,
    EligibleGapBundle,
    VerifiedGapEligibilityService,
    default_stage_statuses,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _uuid(value: str | UUID) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _maybe_uuid(value: Any) -> UUID | None:
    if not value:
        return None
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


def _workspace_payload(row: GapDevelopmentWorkspace) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "research_gap_id": str(row.research_gap_id),
        "gap_version_id": str(row.gap_version_id),
        "finalized_snapshot_id": str(row.finalized_snapshot_id),
        "snapshot_digest": row.snapshot_digest,
        "title": row.title,
        "current_stage": row.current_stage,
        "stage_statuses": dict(row.stage_statuses or default_stage_statuses()),
        "stage_history": list(row.stage_history or []),
        "selected_hypothesis_id": str(row.selected_hypothesis_id) if row.selected_hypothesis_id else None,
        "selected_solution_id": str(row.selected_solution_id) if row.selected_solution_id else None,
        "selected_methodology_id": str(row.selected_methodology_id) if row.selected_methodology_id else None,
        "selected_model_design_id": str(row.selected_model_design_id) if row.selected_model_design_id else None,
        "selected_architecture_version_id": (
            str(row.selected_architecture_version_id) if row.selected_architecture_version_id else None
        ),
        "selected_dataset_version_id": (
            str(row.selected_dataset_version_id) if row.selected_dataset_version_id else None
        ),
        "selected_dataset_split_id": (
            str(row.selected_dataset_split_id) if row.selected_dataset_split_id else None
        ),
        "selected_environment_id": str(row.selected_environment_id) if row.selected_environment_id else None,
        "selected_code_project_id": str(row.selected_code_project_id) if row.selected_code_project_id else None,
        "selected_code_version_id": str(row.selected_code_version_id) if row.selected_code_version_id else None,
        "selected_experiment_id": str(row.selected_experiment_id) if row.selected_experiment_id else None,
        "selected_experiment_run_id": (
            str(row.selected_experiment_run_id) if row.selected_experiment_run_id else None
        ),
        "selected_evaluation_id": str(row.selected_evaluation_id) if row.selected_evaluation_id else None,
        "provenance_summary": dict(row.provenance_summary or {}),
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _execution_job_payload(row: ExecutionJob) -> dict[str, Any]:
    cfg = dict(row.execution_config or {})
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "code_project_id": str(row.code_project_id),
        "code_generation_version_id": str(row.code_generation_version_id),
        "architecture_version_id": str(row.architecture_version_id) if row.architecture_version_id else None,
        "dataset_version_id": str(row.dataset_version_id) if row.dataset_version_id else None,
        "dataset_split_id": str(row.dataset_split_id) if row.dataset_split_id else None,
        "methodology_id": str(row.methodology_id),
        "environment_id": str(row.environment_id),
        "framework": row.framework,
        "execution_type": cfg.get("execution_type", "training"),
        "entry_point": cfg.get("entry_point", ""),
        "status": row.status,
        "exit_code": row.exit_code,
        "failure_category": row.failure_category,
        "error_message": row.error_summary,
        "duration_seconds": row.duration_seconds,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "completed_at": row.finished_at.isoformat() if row.finished_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


class PostgresGapDevelopmentRepository:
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
            return {
                "id": str(row.id),
                "owner_id": row.owner_id,
                "external_id": row.external_id,
                "name": row.name,
            }

    def get_or_create_workspace(
        self,
        owner_id: str,
        bundle: EligibleGapBundle,
    ) -> tuple[dict[str, Any], bool]:
        snap_uuid = _uuid(bundle.finalized_snapshot_id)
        gap_uuid = _uuid(bundle.gap_id)
        proj_uuid = _uuid(bundle.project_id)
        gap_ver_uuid = _uuid(bundle.gap_version_id) if bundle.gap_version_id else None

        created = False
        with self._session_factory() as session:
            with session.begin():
                existing = session.scalar(
                    select(GapDevelopmentWorkspace).where(
                        GapDevelopmentWorkspace.finalized_snapshot_id == snap_uuid,
                        GapDevelopmentWorkspace.owner_id == owner_id,
                    )
                )
                if existing is not None:
                    if str(existing.research_gap_id) != bundle.gap_id:
                        raise ResearchInputValidationError(
                            "Existing development workspace snapshot does not match this research gap."
                        )
                    if existing.snapshot_digest != bundle.snapshot_digest:
                        raise ResearchInputValidationError(
                            "Development workspace snapshot digest mismatch detected."
                        )
                    ws_id = str(existing.id)
                else:
                    created = True
                    # Supersede prior active snapshot workspaces for this gap while preserving their records.
                    prior_rows = session.scalars(
                        select(GapDevelopmentWorkspace).where(
                            GapDevelopmentWorkspace.research_gap_id == gap_uuid,
                            GapDevelopmentWorkspace.owner_id == owner_id,
                            GapDevelopmentWorkspace.status == "active",
                        )
                    ).all()
                    for prior in prior_rows:
                        prior.status = "superseded"

                    row = GapDevelopmentWorkspace(
                        owner_id=owner_id,
                        project_id=proj_uuid,
                        research_gap_id=gap_uuid,
                        gap_version_id=gap_ver_uuid,
                        finalized_snapshot_id=snap_uuid,
                        snapshot_digest=bundle.snapshot_digest,
                        title=bundle.snapshot["title"][:400],
                        current_stage="hypothesis",
                        stage_statuses=default_stage_statuses(),
                        stage_history=[
                            {
                                "timestamp": _utc_now().isoformat(),
                                "action": "workspace_initialized",
                                "from_stage": None,
                                "to_stage": "hypothesis",
                                "actor": owner_id,
                                "note": (
                                    f"Bound to immutable verified snapshot v{bundle.gap_version_number} "
                                    f"({bundle.finalized_snapshot_id})."
                                ),
                            }
                        ],
                        provenance_summary={
                            "research_gap_id": bundle.gap_id,
                            "external_gap_key": bundle.external_gap_key,
                            "gap_version_id": bundle.gap_version_id,
                            "gap_version_number": bundle.gap_version_number,
                            "finalized_snapshot_id": bundle.finalized_snapshot_id,
                            "snapshot_digest": bundle.snapshot_digest,
                            "approved_by": bundle.snapshot.get("approved_by"),
                            "approved_at": bundle.snapshot.get("approved_at"),
                        },
                        status="active",
                    )
                    session.add(row)
                    session.flush()
                    ws_id = str(row.id)

        return self.hydrate_workspace(owner_id, ws_id), created

    def list_project_workspaces(
        self,
        owner_id: str,
        project_id_or_external: str,
    ) -> list[dict[str, Any]]:
        proj = self.resolve_project(owner_id, project_id_or_external)
        if proj is None:
            raise AnalysisNotFoundError("Research project was not found for this user.")
        proj_uuid = _uuid(proj["id"])
        with self._session_factory() as session:
            rows = session.scalars(
                select(GapDevelopmentWorkspace)
                .where(
                    GapDevelopmentWorkspace.owner_id == owner_id,
                    GapDevelopmentWorkspace.project_id == proj_uuid,
                )
                .order_by(desc(GapDevelopmentWorkspace.updated_at))
            ).all()
            return [_workspace_payload(row) for row in rows]

    def get_workspace_for_gap(
        self,
        owner_id: str,
        gap_id: str,
    ) -> dict[str, Any] | None:
        gap_uuid = _maybe_uuid(gap_id)
        if gap_uuid is None:
            raise ResearchInputValidationError("Invalid research gap ID.")
        with self._session_factory() as session:
            gap = session.get(ResearchGap, gap_uuid)
            if gap is None or gap.owner_id != owner_id:
                raise AnalysisNotFoundError("Research gap was not found for this user.")
            if gap.finalized_snapshot_id is not None:
                active_ws = session.scalar(
                    select(GapDevelopmentWorkspace).where(
                        GapDevelopmentWorkspace.owner_id == owner_id,
                        GapDevelopmentWorkspace.finalized_snapshot_id == gap.finalized_snapshot_id,
                    )
                )
                if active_ws is not None:
                    ws_id = str(active_ws.id)
                    return self.hydrate_workspace(owner_id, ws_id)
            latest_ws = session.scalar(
                select(GapDevelopmentWorkspace)
                .where(
                    GapDevelopmentWorkspace.owner_id == owner_id,
                    GapDevelopmentWorkspace.research_gap_id == gap_uuid,
                )
                .order_by(desc(GapDevelopmentWorkspace.created_at))
                .limit(1)
            )
            if latest_ws is None:
                return None
            ws_id = str(latest_ws.id)
        return self.hydrate_workspace(owner_id, ws_id)

    def get_workspace_record(self, owner_id: str, workspace_id: str) -> dict[str, Any]:
        ws_uuid = _maybe_uuid(workspace_id)
        if ws_uuid is None:
            raise ResearchInputValidationError("Invalid development workspace ID.")
        with self._session_factory() as session:
            row = session.get(GapDevelopmentWorkspace, ws_uuid)
            if row is None or row.owner_id != owner_id:
                raise AnalysisNotFoundError("Development workspace was not found for this user.")
            return _workspace_payload(row)

    def hydrate_workspace(self, owner_id: str, workspace_id: str) -> dict[str, Any]:
        ws_uuid = _maybe_uuid(workspace_id)
        if ws_uuid is None:
            raise ResearchInputValidationError("Invalid development workspace ID.")

        with self._session_factory() as session:
            ws = session.get(GapDevelopmentWorkspace, ws_uuid)
            if ws is None or ws.owner_id != owner_id:
                raise AnalysisNotFoundError("Development workspace was not found for this user.")

            gap = session.get(ResearchGap, ws.research_gap_id)
            if gap is None or gap.owner_id != owner_id:
                raise AnalysisNotFoundError("Parent research gap was not found.")
            snap = session.get(GapFinalizedSnapshot, ws.finalized_snapshot_id)

            digest = VerifiedGapEligibilityService.verify_snapshot_integrity(
                gap=gap,
                snapshot=snap,
                expected_snapshot_id=str(ws.finalized_snapshot_id),
            )
            assert snap is not None
            if ws.snapshot_digest != digest:
                raise ResearchInputValidationError(
                    "Workspace digest integrity violation: snapshot digest does not match bound workspace."
                )

            ver_row = session.get(ResearchGapVersion, snap.gap_version_id) if snap.gap_version_id else None
            version_number = ver_row.version_number if ver_row else int(gap.current_version_number or 1)

            ver_reports = session.scalars(
                select(GapVerificationReport)
                .where(
                    GapVerificationReport.project_id == gap.project_id,
                    GapVerificationReport.owner_id == owner_id,
                    or_(
                        GapVerificationReport.research_gap_id == gap.id,
                        GapVerificationReport.gap_id == str(gap.id),
                        GapVerificationReport.gap_id == gap.external_gap_key,
                    ),
                )
                .order_by(desc(GapVerificationReport.created_at))
            ).all()
            report_ids = [vr.id for vr in ver_reports]
            ev_by_report: dict[UUID, list[dict[str, Any]]] = {rid: [] for rid in report_ids}
            if report_ids:
                for ev in session.scalars(
                    select(GapEvidence).where(GapEvidence.verification_report_id.in_(report_ids))
                ).all():
                    ev_by_report[ev.verification_report_id].append(
                        {
                            "id": str(ev.id),
                            "source_title": ev.source_title,
                            "source_identifier_or_url": ev.source_identifier_or_url,
                            "publication_date": ev.publication_date,
                            "retrieval_date": ev.retrieval_date,
                            "evidence_type": ev.evidence_type,
                            "classification": ev.classification,
                            "explanation": ev.explanation,
                            "confidence": ev.confidence,
                            "limitations": ev.limitations,
                        }
                    )

            verification_payloads = [
                {
                    "id": str(vr.id),
                    "verification_mode": vr.verification_mode,
                    "verification_status": vr.verification_status,
                    "novelty_verdict": vr.novelty_verdict,
                    "summary": vr.summary,
                    "supporting_count": vr.supporting_count,
                    "contradicting_count": vr.contradicting_count,
                    "potentially_solved_count": vr.potentially_solved_count,
                    "neutral_count": vr.neutral_count,
                    "already_solved_papers": vr.already_solved_papers or [],
                    "competing_approaches": vr.competing_approaches or [],
                    "alternative_explanations": vr.alternative_explanations or [],
                    "confidence_explanation": vr.confidence_explanation,
                    "limitations": vr.limitations or [],
                    "evidence": ev_by_report.get(vr.id, []),
                    "created_at": vr.created_at.isoformat() if vr.created_at else None,
                }
                for vr in ver_reports
            ]

            frozen_snapshot = {
                "id": str(snap.id),
                "research_gap_id": str(snap.research_gap_id),
                "gap_version_id": str(snap.gap_version_id),
                "gap_version_number": version_number,
                "project_id": str(snap.project_id),
                "title": snap.title,
                "description": snap.description,
                "research_question": snap.research_question,
                "primary_dimension": snap.primary_dimension,
                "originating_papers": list(snap.originating_papers or []),
                "supporting_evidence": list(snap.supporting_evidence or []),
                "contradicting_evidence": list(snap.contradicting_evidence or []),
                "verification_report_ids": list(snap.verification_report_ids or []),
                "known_limitations": list(snap.known_limitations or []),
                "unresolved_assumptions": list(snap.unresolved_assumptions or []),
                "final_notes": snap.final_notes,
                "approved_by": snap.approved_by,
                "content_checksum": digest,
                "immutable_locked": bool(snap.immutable_locked),
                "approved_at": snap.approved_at.isoformat() if snap.approved_at else None,
            }

            is_snapshot_active = (
                gap.status == "verified"
                and not gap.is_discarded
                and gap.finalized_snapshot_id is not None
                and str(gap.finalized_snapshot_id) == str(snap.id)
            )
            live_gap_state = {
                "id": str(gap.id),
                "external_gap_key": gap.external_gap_key,
                "status": gap.status,
                "verification_status": gap.last_verification_status,
                "why_it_matters": gap.why_it_matters,
                "confidence": gap.confidence,
                "active_finalized_snapshot_id": (
                    str(gap.finalized_snapshot_id) if gap.finalized_snapshot_id else None
                ),
                "current_version_number": gap.current_version_number,
                "is_snapshot_active": is_snapshot_active,
                "is_reopened_or_superseded": (not is_snapshot_active) or (ws.status == "superseded"),
                "eligibility_message": (
                    None
                    if is_snapshot_active
                    else "This gap has since changed status or been superseded by a newer snapshot. "
                    "Existing snapshot-bound artifacts remain readable with preserved provenance; "
                    "re-verify and approve a new snapshot to resume mutations."
                ),
            }

            # Stage 1: Hypotheses bound to snapshot or workspace
            existing_tables = set(inspect(session.bind).get_table_names())
            hyp_rows: list[ResearchHypothesis] = []
            if ResearchHypothesis.__tablename__ in existing_tables:
                hyp_rows = session.scalars(
                    select(ResearchHypothesis)
                    .where(
                        ResearchHypothesis.owner_id == owner_id,
                        ResearchHypothesis.project_id == ws.project_id,
                        or_(
                            ResearchHypothesis.finalized_snapshot_id == ws.finalized_snapshot_id,
                            ResearchHypothesis.development_workspace_id == ws.id,
                        ),
                    )
                    .order_by(ResearchHypothesis.created_at)
                ).all()
            hyp_ids = [r.id for r in hyp_rows]

            # Stage 2: Solution designs
            sol_rows: list[SolutionDesign] = []
            if SolutionDesign.__tablename__ in existing_tables:
                sol_conds = [
                    SolutionDesign.finalized_snapshot_id == ws.finalized_snapshot_id,
                    SolutionDesign.development_workspace_id == ws.id,
                ]
                if hyp_ids:
                    sol_conds.append(SolutionDesign.hypothesis_id.in_(hyp_ids))
                sol_rows = session.scalars(
                    select(SolutionDesign)
                    .where(
                        SolutionDesign.owner_id == owner_id,
                        SolutionDesign.project_id == ws.project_id,
                        or_(*sol_conds),
                    )
                    .order_by(SolutionDesign.created_at)
                ).all()
            sol_ids = [r.id for r in sol_rows]

            # Stage 3: Methodologies
            meth_rows: list[ResearchMethodology] = []
            if ResearchMethodology.__tablename__ in existing_tables:
                meth_conds = [
                    ResearchMethodology.finalized_snapshot_id == ws.finalized_snapshot_id,
                    ResearchMethodology.development_workspace_id == ws.id,
                ]
                if sol_ids:
                    meth_conds.append(ResearchMethodology.solution_design_id.in_(sol_ids))
                meth_rows = session.scalars(
                    select(ResearchMethodology)
                    .where(
                        ResearchMethodology.owner_id == owner_id,
                        ResearchMethodology.project_id == ws.project_id,
                        or_(*meth_conds),
                    )
                    .order_by(ResearchMethodology.updated_at)
                ).all()
            meth_ids = [r.id for r in meth_rows]

            # Stage 4: Model designs + architecture versions
            model_rows: list[ModelDesign] = []
            if ModelDesign.__tablename__ in existing_tables:
                model_conds = [
                    ModelDesign.finalized_snapshot_id == ws.finalized_snapshot_id,
                    ModelDesign.development_workspace_id == ws.id,
                ]
                if sol_ids:
                    model_conds.append(ModelDesign.solution_design_id.in_(sol_ids))
                if meth_ids:
                    model_conds.append(ModelDesign.methodology_id.in_(meth_ids))
                model_rows = session.scalars(
                    select(ModelDesign)
                    .where(
                        ModelDesign.owner_id == owner_id,
                        ModelDesign.project_id == ws.project_id,
                        or_(*model_conds),
                    )
                    .order_by(ModelDesign.created_at)
                ).all()
            model_ids = [r.id for r in model_rows]
            model_payloads: list[dict[str, Any]] = []
            for mrow in model_rows:
                vers = (
                    session.scalars(
                        select(ModelArchitectureVersion)
                        .where(ModelArchitectureVersion.model_design_id == mrow.id)
                        .order_by(ModelArchitectureVersion.version_number)
                    ).all()
                    if ModelArchitectureVersion.__tablename__ in existing_tables
                    else []
                )
                payload = _design_payload(mrow)
                payload["versions"] = [
                    {
                        "id": str(v.id),
                        "version_number": v.version_number,
                        "change_summary": v.change_summary,
                        "architecture_spec": v.architecture_spec or {},
                        "validation_report": v.validation_report or {},
                        "created_at": v.created_at.isoformat() if v.created_at else None,
                    }
                    for v in vers
                ]
                model_payloads.append(payload)

            # Stage 5: Project datasets, versions, splits & environments
            datasets_payloads: list[dict[str, Any]] = []
            if ResearchDataset.__tablename__ in existing_tables:
                dataset_rows = session.scalars(
                    select(ResearchDataset)
                    .where(
                        ResearchDataset.owner_id == owner_id,
                        ResearchDataset.project_id == ws.project_id,
                        ResearchDataset.status != "deleted",
                    )
                    .order_by(desc(ResearchDataset.updated_at))
                ).all()
                for ds in dataset_rows:
                    ds_vers = (
                        session.scalars(
                            select(DatasetVersion)
                            .where(DatasetVersion.dataset_id == ds.id)
                            .order_by(desc(DatasetVersion.version_number))
                        ).all()
                        if DatasetVersion.__tablename__ in existing_tables
                        else []
                    )
                    ds_splits = (
                        session.scalars(
                            select(DatasetSplit)
                            .where(DatasetSplit.dataset_id == ds.id)
                            .order_by(desc(DatasetSplit.created_at))
                        ).all()
                        if DatasetSplit.__tablename__ in existing_tables
                        else []
                    )
                    ds_dict = _dataset_payload(ds)
                    ds_dict["versions"] = [_dataset_version_payload(v) for v in ds_vers]
                    ds_dict["splits"] = [_split_payload(s) for s in ds_splits]
                    datasets_payloads.append(ds_dict)

            env_rows: list[ResearchEnvironment] = []
            if ResearchEnvironment.__tablename__ in existing_tables:
                env_rows = session.scalars(
                    select(ResearchEnvironment)
                    .where(
                        ResearchEnvironment.owner_id == owner_id,
                        ResearchEnvironment.is_active.is_(True),
                        or_(
                            ResearchEnvironment.project_id == ws.project_id,
                            ResearchEnvironment.project_id.is_(None),
                        ),
                    )
                    .order_by(desc(ResearchEnvironment.updated_at))
                ).all()

            # Stage 6: Code projects & sandbox execution jobs
            cp_rows: list[ResearchCodeProject] = []
            if ResearchCodeProject.__tablename__ in existing_tables:
                cp_conds = [
                    ResearchCodeProject.finalized_snapshot_id == ws.finalized_snapshot_id,
                    ResearchCodeProject.development_workspace_id == ws.id,
                ]
                if model_ids:
                    cp_conds.append(ResearchCodeProject.model_design_id.in_(model_ids))
                cp_rows = session.scalars(
                    select(ResearchCodeProject)
                    .where(
                        ResearchCodeProject.owner_id == owner_id,
                        ResearchCodeProject.project_id == ws.project_id,
                        or_(*cp_conds),
                    )
                    .order_by(ResearchCodeProject.created_at)
                ).all()
            cp_ids = [r.id for r in cp_rows]
            cp_payloads: list[dict[str, Any]] = []
            for cp in cp_rows:
                cvers = (
                    session.scalars(
                        select(CodeGenerationVersion)
                        .where(CodeGenerationVersion.code_project_id == cp.id)
                        .order_by(CodeGenerationVersion.version_number)
                    ).all()
                    if CodeGenerationVersion.__tablename__ in existing_tables
                    else []
                )
                cpd = _code_project_payload(cp)
                cpd["versions"] = [_code_version_payload(v) for v in cvers]
                cp_payloads.append(cpd)

            exec_jobs: list[dict[str, Any]] = []
            if cp_ids and ExecutionJob.__tablename__ in existing_tables:
                job_rows = session.scalars(
                    select(ExecutionJob)
                    .where(
                        ExecutionJob.owner_id == owner_id,
                        ExecutionJob.project_id == ws.project_id,
                        ExecutionJob.code_project_id.in_(cp_ids),
                    )
                    .order_by(desc(ExecutionJob.created_at))
                ).all()
                exec_jobs = [_execution_job_payload(j) for j in job_rows]

            # Stage 7: Experiments, runs & evaluations
            exp_rows: list[ResearchExperiment] = []
            if ResearchExperiment.__tablename__ in existing_tables:
                exp_conds = [
                    ResearchExperiment.finalized_snapshot_id == ws.finalized_snapshot_id,
                    ResearchExperiment.development_workspace_id == ws.id,
                ]
                if model_ids:
                    exp_conds.append(ResearchExperiment.model_design_id.in_(model_ids))
                exp_rows = session.scalars(
                    select(ResearchExperiment)
                    .where(
                        ResearchExperiment.owner_id == owner_id,
                        ResearchExperiment.project_id == ws.project_id,
                        or_(*exp_conds),
                    )
                    .order_by(desc(ResearchExperiment.created_at))
                ).all()
            exp_ids = [r.id for r in exp_rows]
            exp_payloads: list[dict[str, Any]] = []
            for exp in exp_rows:
                cfgs = (
                    session.scalars(
                        select(ExperimentConfigVersion)
                        .where(ExperimentConfigVersion.experiment_id == exp.id)
                        .order_by(desc(ExperimentConfigVersion.version_number))
                    ).all()
                    if ExperimentConfigVersion.__tablename__ in existing_tables
                    else []
                )
                runs = (
                    session.scalars(
                        select(ExperimentRun)
                        .where(ExperimentRun.experiment_id == exp.id)
                        .order_by(desc(ExperimentRun.created_at))
                    ).all()
                    if ExperimentRun.__tablename__ in existing_tables
                    else []
                )
                jobs_by_id = {j["id"]: j for j in exec_jobs}
                exp_runs = []
                for r in runs:
                    r_dict = _run_payload(r)
                    matched_job = jobs_by_id.get(r_dict.get("execution_job_id"))
                    if matched_job:
                        r_dict["execution_job"] = matched_job
                        if matched_job.get("status") and matched_job["status"] != r_dict.get("status"):
                            r_dict["status"] = matched_job["status"]
                    exp_runs.append(r_dict)
                exp_dict = _exp_payload(exp)
                exp_dict["config_versions"] = [_cfg_payload(c) for c in cfgs]
                exp_dict["runs"] = exp_runs
                exp_payloads.append(exp_dict)

            eval_payloads: list[dict[str, Any]] = []
            if exp_ids and ModelEvaluation.__tablename__ in existing_tables:
                eval_rows = session.scalars(
                    select(ModelEvaluation)
                    .where(
                        ModelEvaluation.owner_id == owner_id,
                        ModelEvaluation.project_id == ws.project_id,
                        ModelEvaluation.experiment_id.in_(exp_ids),
                    )
                    .order_by(desc(ModelEvaluation.created_at))
                ).all()
                for ev_row in eval_rows:
                    mrows = session.scalars(
                        select(EvaluationMetricResult).where(
                            EvaluationMetricResult.evaluation_id == ev_row.id
                        )
                    ).all()
                    eval_payloads.append(_eval_payload(ev_row, mrows))

            ws_dict = _workspace_payload(ws)
            ws_dict["frozen_snapshot"] = frozen_snapshot
            ws_dict["live_gap_state"] = live_gap_state
            ws_dict["verification_reports"] = verification_payloads
            ws_dict["artifacts"] = {
                "hypotheses": [_hypothesis_payload(h) for h in hyp_rows],
                "solution_designs": [_solution_payload(s) for s in sol_rows],
                "methodologies": [_methodology_payload(m) for m in meth_rows],
                "model_designs": model_payloads,
                "datasets": datasets_payloads,
                "environments": [_environment_payload(e) for e in env_rows],
                "code_projects": cp_payloads,
                "execution_jobs": exec_jobs,
                "experiments": exp_payloads,
                "evaluations": eval_payloads,
            }
            return ws_dict

    def update_workspace_state(
        self,
        owner_id: str,
        workspace_id: str,
        *,
        current_stage: str | None = None,
        stage_statuses_patch: dict[str, str] | None = None,
        history_entry: dict[str, Any] | None = None,
        selected_updates: dict[str, str | None] | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        ws_uuid = _uuid(workspace_id)
        with self._session_factory() as session:
            with session.begin():
                ws = session.get(GapDevelopmentWorkspace, ws_uuid)
                if ws is None or ws.owner_id != owner_id:
                    raise AnalysisNotFoundError("Development workspace was not found for this user.")
                if current_stage is not None:
                    if current_stage not in DEVELOPMENT_STAGES:
                        raise ResearchInputValidationError(f"Invalid development stage '{current_stage}'.")
                    ws.current_stage = current_stage
                if stage_statuses_patch:
                    merged = dict(ws.stage_statuses or default_stage_statuses())
                    for k, v in stage_statuses_patch.items():
                        if k in STAGE_SEQUENCE:
                            merged[k] = v
                    ws.stage_statuses = merged
                if history_entry:
                    hist = list(ws.stage_history or [])
                    hist.append(history_entry)
                    ws.stage_history = hist
                if selected_updates:
                    allowed = {
                        "selected_hypothesis_id",
                        "selected_solution_id",
                        "selected_methodology_id",
                        "selected_model_design_id",
                        "selected_architecture_version_id",
                        "selected_dataset_version_id",
                        "selected_dataset_split_id",
                        "selected_environment_id",
                        "selected_code_project_id",
                        "selected_code_version_id",
                        "selected_experiment_id",
                        "selected_experiment_run_id",
                        "selected_evaluation_id",
                    }
                    for key, val in selected_updates.items():
                        if key in allowed:
                            setattr(ws, key, _maybe_uuid(val))
                if status is not None:
                    if status not in {"active", "superseded", "completed"}:
                        raise ResearchInputValidationError(f"Invalid workspace status '{status}'.")
                    ws.status = status
        return self.hydrate_workspace(owner_id, workspace_id)

    def stamp_provenance(
        self,
        *,
        owner_id: str,
        model_cls: type,
        record_id: str,
        bundle: EligibleGapBundle,
        workspace_id: str,
    ) -> None:
        rec_uuid = _maybe_uuid(record_id)
        if rec_uuid is None:
            return
        with self._session_factory() as session:
            with session.begin():
                row = session.get(model_cls, rec_uuid)
                if row is None or getattr(row, "owner_id", None) != owner_id:
                    return
                row.research_gap_id = _uuid(bundle.gap_id)
                row.finalized_snapshot_id = _uuid(bundle.finalized_snapshot_id)
                row.snapshot_digest = bundle.snapshot_digest
                row.development_workspace_id = _uuid(workspace_id)
                if hasattr(row, "gap_version_id") and bundle.gap_version_id:
                    row.gap_version_id = _uuid(bundle.gap_version_id)

    def save_hypotheses_batch(
        self,
        owner_id: str,
        workspace_id: str,
        *,
        hypotheses: list[Any],
        bundle: EligibleGapBundle,
        history_entry: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Persist generated hypotheses and workspace audit trail atomically in a single DB transaction."""
        ws_uuid = _uuid(workspace_id)
        saved_items: list[dict[str, Any]] = []
        with self._session_factory() as session:
            with session.begin():
                ws = session.get(GapDevelopmentWorkspace, ws_uuid)
                if ws is None or ws.owner_id != owner_id:
                    raise AnalysisNotFoundError("Development workspace was not found for this user.")

                for hyp in hypotheses:
                    row = ResearchHypothesis(
                        project_id=_uuid(bundle.project_id),
                        owner_id=owner_id,
                        source_gap_id=hyp.source_gap_id,
                        research_gap_id=_uuid(bundle.gap_id),
                        gap_version_id=_maybe_uuid(bundle.gap_version_id),
                        finalized_snapshot_id=_uuid(bundle.finalized_snapshot_id),
                        snapshot_digest=bundle.snapshot_digest,
                        development_workspace_id=ws.id,
                        verification_report_id=_maybe_uuid(hyp.verification_report_id),
                        title=hyp.title,
                        problem_statement=hyp.problem_statement,
                        hypothesis_statement=hyp.hypothesis_statement,
                        expected_outcome=hyp.expected_outcome,
                        measurable_variables=list(hyp.measurable_variables),
                        assumptions=list(hyp.assumptions),
                        validation_criteria=list(hyp.validation_criteria),
                        status="proposed",
                        review_notes=hyp.review_notes,
                    )
                    session.add(row)
                    session.flush()
                    saved_items.append(_hypothesis_payload(row))

                merged = dict(ws.stage_statuses or default_stage_statuses())
                if merged.get("hypothesis") in {None, "not_started"}:
                    merged["hypothesis"] = "in_progress"
                ws.stage_statuses = merged
                hist = list(ws.stage_history or [])
                hist.append(history_entry)
                ws.stage_history = hist

        return saved_items, self.hydrate_workspace(owner_id, workspace_id)
