"""Owner-scoped PostgreSQL persistence for Phase 1 Research Lifecycle entities."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from database.models.research_lifecycle import (
    GapEvidence,
    GapVerificationReport,
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.models.research_workspace import ResearchProject
from database.session import SessionLocal
from research_core.schemas.lifecycle import (
    GapVerificationReportData,
    HypothesisData,
    MethodologyData,
    ProvenanceEvidenceRecord,
    SolutionDesignData,
)


def _uuid(value: str | UUID) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _maybe_uuid(value: str | UUID | None) -> UUID | None:
    if not value:
        return None
    try:
        return _uuid(value)
    except ValueError:
        return None


def _evidence_payload(row: GapEvidence) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "verification_report_id": str(row.verification_report_id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "source_title": row.source_title,
        "source_identifier_or_url": row.source_identifier_or_url,
        "publication_date": row.publication_date,
        "retrieval_date": row.retrieval_date,
        "evidence_type": row.evidence_type,
        "classification": row.classification,
        "explanation": row.explanation,
        "confidence": row.confidence,
        "limitations": row.limitations,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _verification_payload(row: GapVerificationReport, evidence_rows: list[GapEvidence]) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "gap_id": row.gap_id,
        "gap_title": row.gap_title,
        "gap_description": row.gap_description,
        "source_gap_report_id": str(row.source_gap_report_id) if row.source_gap_report_id else None,
        "verification_status": row.verification_status,
        "novelty_verdict": row.novelty_verdict,
        "summary": row.summary,
        "supporting_count": row.supporting_count,
        "contradicting_count": row.contradicting_count,
        "potentially_solved_count": row.potentially_solved_count,
        "already_solved_papers": row.already_solved_papers or [],
        "evidence": [_evidence_payload(ev) for ev in evidence_rows],
        "search_queries_used": row.search_queries_used or [],
        "search_coverage_notes": row.search_coverage_notes or [],
        "limitations": row.limitations or [],
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _hypothesis_payload(row: ResearchHypothesis) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "source_gap_id": row.source_gap_id,
        "research_gap_id": str(row.research_gap_id) if row.research_gap_id else None,
        "gap_version_id": str(row.gap_version_id) if row.gap_version_id else None,
        "finalized_snapshot_id": str(row.finalized_snapshot_id) if row.finalized_snapshot_id else None,
        "snapshot_digest": row.snapshot_digest,
        "development_workspace_id": str(row.development_workspace_id) if row.development_workspace_id else None,
        "verification_report_id": str(row.verification_report_id) if row.verification_report_id else None,
        "title": row.title,
        "problem_statement": row.problem_statement,
        "hypothesis_statement": row.hypothesis_statement,
        "expected_outcome": row.expected_outcome,
        "measurable_variables": row.measurable_variables or [],
        "assumptions": row.assumptions or [],
        "validation_criteria": row.validation_criteria or [],
        "status": row.status,
        "review_notes": row.review_notes,
        "version": int(getattr(row, "version", 1) or 1),
        "version_history": list(getattr(row, "version_history", None) or []),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _solution_payload(row: SolutionDesign) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "hypothesis_id": str(row.hypothesis_id),
        "research_gap_id": str(row.research_gap_id) if row.research_gap_id else None,
        "finalized_snapshot_id": str(row.finalized_snapshot_id) if row.finalized_snapshot_id else None,
        "snapshot_digest": row.snapshot_digest,
        "development_workspace_id": str(row.development_workspace_id) if row.development_workspace_id else None,
        "title": row.title,
        "model_strategy": row.model_strategy,
        "pretrained_justification": row.pretrained_justification,
        "research_problem": row.research_problem,
        "proposed_approach": row.proposed_approach,
        "technical_reasoning": row.technical_reasoning,
        "expected_advantages": row.expected_advantages or [],
        "limitations": row.limitations or [],
        "implementation_complexity": row.implementation_complexity,
        "dataset_requirements": row.dataset_requirements or [],
        "computational_requirements": row.computational_requirements or {},
        "evaluation_metrics": row.evaluation_metrics or [],
        "relevant_literature": row.relevant_literature or [],
        "unresolved_questions": row.unresolved_questions or [],
        "status": row.status,
        "review_notes": row.review_notes,
        "version": int(getattr(row, "version", 1) or 1),
        "version_history": list(getattr(row, "version_history", None) or []),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _methodology_payload(row: ResearchMethodology) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "solution_design_id": str(row.solution_design_id),
        "research_gap_id": str(row.research_gap_id) if row.research_gap_id else None,
        "finalized_snapshot_id": str(row.finalized_snapshot_id) if row.finalized_snapshot_id else None,
        "snapshot_digest": row.snapshot_digest,
        "development_workspace_id": str(row.development_workspace_id) if row.development_workspace_id else None,
        "title": row.title,
        "version": row.version,
        "architecture_description": row.architecture_description,
        "component_descriptions": row.component_descriptions or [],
        "data_preprocessing": row.data_preprocessing if row.data_preprocessing is not None else [],
        "dataset_split_strategy": row.dataset_split_strategy,
        "baseline_methods": row.baseline_methods or [],
        "proposed_method": row.proposed_method,
        "training_strategy": row.training_strategy,
        "hyperparameters": row.hyperparameters or {},
        "evaluation_metrics": row.evaluation_metrics or [],
        "ablation_studies": row.ablation_studies or [],
        "reproducibility_requirements": row.reproducibility_requirements if row.reproducibility_requirements is not None else [],
        "expected_computational_resources": row.expected_computational_resources if row.expected_computational_resources is not None else {},
        "version_history": row.version_history or [],
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class PostgresLifecycleRepository:
    """Owner-scoped repository for Phase 1 verification, hypothesis, solution, and methodology tables."""

    def __init__(self, session_factory: Callable[[], Session] | None = None) -> None:
        self._session_factory = session_factory or SessionLocal

    def resolve_project(self, owner_id: str, project_id_or_external: str) -> dict[str, Any] | None:
        """Look up a project belonging strictly to owner_id by UUID or external_id."""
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
                "description": row.description,
            }

    def save_verification_report(self, report: GapVerificationReportData) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = GapVerificationReport(
                    project_id=_uuid(report.project_id),
                    owner_id=report.owner_id,
                    gap_id=report.gap_id,
                    gap_title=report.gap_title,
                    gap_description=report.gap_description,
                    source_gap_report_id=_maybe_uuid(report.source_gap_report_id),
                    verification_status=report.verification_status,
                    novelty_verdict=report.novelty_verdict,
                    summary=report.summary,
                    supporting_count=report.supporting_count,
                    contradicting_count=report.contradicting_count,
                    potentially_solved_count=report.potentially_solved_count,
                    already_solved_papers=list(report.already_solved_papers),
                    search_queries_used=list(report.search_queries_used),
                    search_coverage_notes=list(report.search_coverage_notes),
                    limitations=list(report.limitations),
                )
                session.add(row)
                session.flush()

                ev_rows: list[GapEvidence] = []
                for ev in report.evidence:
                    item: ProvenanceEvidenceRecord = ev
                    ev_row = GapEvidence(
                        verification_report_id=row.id,
                        project_id=_uuid(report.project_id),
                        owner_id=report.owner_id,
                        source_title=item.source_title,
                        source_identifier_or_url=item.source_identifier_or_url,
                        publication_date=item.publication_date,
                        retrieval_date=item.retrieval_date,
                        evidence_type=item.evidence_type,
                        classification=item.classification,
                        explanation=item.explanation,
                        confidence=item.confidence,
                        limitations=item.limitations,
                    )
                    session.add(ev_row)
                    ev_rows.append(ev_row)
                session.flush()
                return _verification_payload(row, ev_rows)

    def get_latest_verification_report(
        self,
        owner_id: str,
        project_id: str,
        gap_id: str,
    ) -> dict[str, Any] | None:
        with self._session_factory() as session:
            row = session.scalar(
                select(GapVerificationReport)
                .where(
                    GapVerificationReport.owner_id == owner_id,
                    GapVerificationReport.project_id == _uuid(project_id),
                    GapVerificationReport.gap_id == gap_id,
                )
                .order_by(desc(GapVerificationReport.created_at))
                .limit(1)
            )
            if row is None:
                return None
            ev_rows = list(
                session.scalars(
                    select(GapEvidence)
                    .where(
                        GapEvidence.verification_report_id == row.id,
                        GapEvidence.owner_id == owner_id,
                    )
                    .order_by(GapEvidence.created_at)
                ).all()
            )
            return _verification_payload(row, ev_rows)

    def save_hypothesis(self, hypothesis: HypothesisData) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = ResearchHypothesis(
                    project_id=_uuid(hypothesis.project_id),
                    owner_id=hypothesis.owner_id,
                    source_gap_id=hypothesis.source_gap_id,
                    research_gap_id=_maybe_uuid(hypothesis.research_gap_id),
                    gap_version_id=_maybe_uuid(hypothesis.gap_version_id),
                    finalized_snapshot_id=_maybe_uuid(hypothesis.finalized_snapshot_id),
                    snapshot_digest=hypothesis.snapshot_digest,
                    development_workspace_id=_maybe_uuid(hypothesis.development_workspace_id),
                    verification_report_id=_maybe_uuid(hypothesis.verification_report_id),
                    title=hypothesis.title,
                    problem_statement=hypothesis.problem_statement,
                    hypothesis_statement=hypothesis.hypothesis_statement,
                    expected_outcome=hypothesis.expected_outcome,
                    measurable_variables=list(hypothesis.measurable_variables),
                    assumptions=list(hypothesis.assumptions),
                    validation_criteria=list(hypothesis.validation_criteria),
                    status=hypothesis.status,
                    review_notes=hypothesis.review_notes,
                )
                session.add(row)
                session.flush()
                return _hypothesis_payload(row)

    def list_hypotheses(self, owner_id: str, project_id: str, *, gap_id: str | None = None) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            stmt = select(ResearchHypothesis).where(
                ResearchHypothesis.owner_id == owner_id,
                ResearchHypothesis.project_id == _uuid(project_id),
            )
            if gap_id:
                stmt = stmt.where(ResearchHypothesis.source_gap_id == gap_id)
            rows = session.scalars(stmt.order_by(desc(ResearchHypothesis.created_at))).all()
            return [_hypothesis_payload(row) for row in rows]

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
            return _hypothesis_payload(row) if row else None

    def update_hypothesis(self, owner_id: str, hypothesis_id: str, updated: HypothesisData) -> dict[str, Any] | None:
        hid = _maybe_uuid(hypothesis_id)
        if hid is None:
            return None
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ResearchHypothesis).where(
                        ResearchHypothesis.owner_id == owner_id,
                        ResearchHypothesis.id == hid,
                    )
                )
                if row is None:
                    return None
                row.title = updated.title
                row.problem_statement = updated.problem_statement
                row.hypothesis_statement = updated.hypothesis_statement
                row.expected_outcome = updated.expected_outcome
                row.measurable_variables = list(updated.measurable_variables)
                row.assumptions = list(updated.assumptions)
                row.validation_criteria = list(updated.validation_criteria)
                row.status = updated.status
                row.review_notes = updated.review_notes
                row.version = int(updated.version or 1)
                row.version_history = list(updated.version_history)
                row.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _hypothesis_payload(row)

    def save_solution_design(self, design: SolutionDesignData) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                hyp_uuid = _uuid(design.hypothesis_id)
                hyp_row = session.get(ResearchHypothesis, hyp_uuid)
                gap_uuid = _maybe_uuid(design.research_gap_id) or (hyp_row.research_gap_id if hyp_row else None)
                snap_uuid = _maybe_uuid(design.finalized_snapshot_id) or (hyp_row.finalized_snapshot_id if hyp_row else None)
                digest = design.snapshot_digest or (hyp_row.snapshot_digest if hyp_row else None)
                dev_ws_uuid = _maybe_uuid(design.development_workspace_id) or (hyp_row.development_workspace_id if hyp_row else None)
                row = SolutionDesign(
                    project_id=_uuid(design.project_id),
                    owner_id=design.owner_id,
                    hypothesis_id=hyp_uuid,
                    research_gap_id=gap_uuid,
                    finalized_snapshot_id=snap_uuid,
                    snapshot_digest=digest,
                    development_workspace_id=dev_ws_uuid,
                    title=design.title,
                    model_strategy=design.model_strategy,
                    pretrained_justification=design.pretrained_justification,
                    research_problem=design.research_problem,
                    proposed_approach=design.proposed_approach,
                    technical_reasoning=design.technical_reasoning,
                    expected_advantages=list(design.expected_advantages),
                    limitations=list(design.limitations),
                    implementation_complexity=design.implementation_complexity,
                    dataset_requirements=list(design.dataset_requirements),
                    computational_requirements=design.computational_requirements,
                    evaluation_metrics=list(design.evaluation_metrics),
                    relevant_literature=list(design.relevant_literature),
                    unresolved_questions=list(design.unresolved_questions),
                    status=design.status,
                    review_notes=design.review_notes,
                )
                session.add(row)
                session.flush()
                return _solution_payload(row)

    def list_solution_designs(self, owner_id: str, hypothesis_id: str) -> list[dict[str, Any]]:
        hid = _maybe_uuid(hypothesis_id)
        if hid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(SolutionDesign)
                .where(
                    SolutionDesign.owner_id == owner_id,
                    SolutionDesign.hypothesis_id == hid,
                )
                .order_by(SolutionDesign.created_at)
            ).all()
            return [_solution_payload(row) for row in rows]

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
            return _solution_payload(row) if row else None

    def update_solution_design(self, owner_id: str, solution_id: str, updated: SolutionDesignData) -> dict[str, Any] | None:
        sid = _maybe_uuid(solution_id)
        if sid is None:
            return None
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(SolutionDesign).where(
                        SolutionDesign.owner_id == owner_id,
                        SolutionDesign.id == sid,
                    )
                )
                if row is None:
                    return None
                row.title = updated.title
                row.model_strategy = updated.model_strategy
                row.pretrained_justification = updated.pretrained_justification
                row.proposed_approach = updated.proposed_approach
                row.technical_reasoning = updated.technical_reasoning
                row.expected_advantages = list(updated.expected_advantages)
                row.limitations = list(updated.limitations)
                row.implementation_complexity = updated.implementation_complexity
                row.dataset_requirements = list(updated.dataset_requirements)
                row.computational_requirements = updated.computational_requirements
                row.evaluation_metrics = list(updated.evaluation_metrics)
                row.relevant_literature = list(updated.relevant_literature)
                row.unresolved_questions = list(updated.unresolved_questions)
                row.status = updated.status
                row.review_notes = updated.review_notes
                row.version = int(updated.version or 1)
                row.version_history = list(updated.version_history)
                row.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _solution_payload(row)

    def save_or_replace_methodology(self, methodology: MethodologyData) -> dict[str, Any]:
        sol_uuid = _uuid(methodology.solution_design_id)
        with self._session_factory() as session:
            with session.begin():
                existing = session.scalar(
                    select(ResearchMethodology).where(
                        ResearchMethodology.owner_id == methodology.owner_id,
                        ResearchMethodology.solution_design_id == sol_uuid,
                    )
                )
                if existing is not None:
                    history = list(existing.version_history or [])
                    history.append({
                        "version": existing.version,
                        "captured_at": datetime.now(timezone.utc).isoformat(),
                        "change_summary": "Regenerated methodology from solution design",
                        "title": existing.title,
                        "architecture_description": existing.architecture_description,
                        "component_descriptions": existing.component_descriptions,
                        "data_preprocessing": existing.data_preprocessing,
                        "dataset_split_strategy": existing.dataset_split_strategy,
                        "baseline_methods": existing.baseline_methods,
                        "proposed_method": existing.proposed_method,
                        "training_strategy": existing.training_strategy,
                        "hyperparameters": existing.hyperparameters,
                        "evaluation_metrics": existing.evaluation_metrics,
                        "ablation_studies": existing.ablation_studies,
                        "reproducibility_requirements": existing.reproducibility_requirements,
                        "expected_computational_resources": existing.expected_computational_resources,
                    })
                    existing.title = methodology.title
                    existing.version = existing.version + 1
                    existing.architecture_description = methodology.architecture_description
                    existing.component_descriptions = list(methodology.component_descriptions)
                    existing.data_preprocessing = methodology.data_preprocessing
                    existing.dataset_split_strategy = methodology.dataset_split_strategy
                    existing.baseline_methods = list(methodology.baseline_methods)
                    existing.proposed_method = methodology.proposed_method
                    existing.training_strategy = methodology.training_strategy
                    existing.hyperparameters = dict(methodology.hyperparameters)
                    existing.evaluation_metrics = list(methodology.evaluation_metrics)
                    existing.ablation_studies = list(methodology.ablation_studies)
                    existing.reproducibility_requirements = methodology.reproducibility_requirements
                    existing.expected_computational_resources = methodology.expected_computational_resources
                    existing.version_history = history
                    existing.updated_at = datetime.now(timezone.utc)
                    session.flush()
                    return _methodology_payload(existing)

                row = ResearchMethodology(
                    project_id=_uuid(methodology.project_id),
                    owner_id=methodology.owner_id,
                    solution_design_id=sol_uuid,
                    research_gap_id=_maybe_uuid(methodology.research_gap_id) or (sol_row.research_gap_id if (sol_row := session.get(SolutionDesign, sol_uuid)) else None),
                    finalized_snapshot_id=_maybe_uuid(methodology.finalized_snapshot_id) or (sol_row.finalized_snapshot_id if sol_row else None),
                    snapshot_digest=methodology.snapshot_digest or (sol_row.snapshot_digest if sol_row else None),
                    development_workspace_id=_maybe_uuid(methodology.development_workspace_id) or (sol_row.development_workspace_id if sol_row else None),
                    title=methodology.title,
                    version=methodology.version,
                    architecture_description=methodology.architecture_description,
                    component_descriptions=list(methodology.component_descriptions),
                    data_preprocessing=methodology.data_preprocessing,
                    dataset_split_strategy=methodology.dataset_split_strategy,
                    baseline_methods=list(methodology.baseline_methods),
                    proposed_method=methodology.proposed_method,
                    training_strategy=methodology.training_strategy,
                    hyperparameters=dict(methodology.hyperparameters),
                    evaluation_metrics=list(methodology.evaluation_metrics),
                    ablation_studies=list(methodology.ablation_studies),
                    reproducibility_requirements=methodology.reproducibility_requirements,
                    expected_computational_resources=methodology.expected_computational_resources,
                    version_history=list(methodology.version_history),
                )
                session.add(row)
                session.flush()
                return _methodology_payload(row)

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
            return _methodology_payload(row) if row else None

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
            return _methodology_payload(row) if row else None

    def update_methodology(self, owner_id: str, methodology_id: str, updated: MethodologyData) -> dict[str, Any] | None:
        mid = _maybe_uuid(methodology_id)
        if mid is None:
            return None
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ResearchMethodology).where(
                        ResearchMethodology.owner_id == owner_id,
                        ResearchMethodology.id == mid,
                    )
                )
                if row is None:
                    return None
                row.title = updated.title
                row.version = updated.version
                row.architecture_description = updated.architecture_description
                row.component_descriptions = list(updated.component_descriptions)
                row.data_preprocessing = updated.data_preprocessing
                row.dataset_split_strategy = updated.dataset_split_strategy
                row.baseline_methods = list(updated.baseline_methods)
                row.proposed_method = updated.proposed_method
                row.training_strategy = updated.training_strategy
                row.hyperparameters = dict(updated.hyperparameters)
                row.evaluation_metrics = list(updated.evaluation_metrics)
                row.ablation_studies = list(updated.ablation_studies)
                row.reproducibility_requirements = updated.reproducibility_requirements
                row.expected_computational_resources = updated.expected_computational_resources
                row.version_history = list(updated.version_history)
                row.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _methodology_payload(row)
