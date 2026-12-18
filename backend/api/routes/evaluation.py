"""Owner-scoped Phase 8 Evaluation, Statistical Analysis, Ablation, Errors, Robustness, HPO & Proposals routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from adapters.persistence.postgres_evaluation import PostgresEvaluationRepository
from adapters.persistence.postgres_execution import PostgresExecutionRepository
from api.client_identity import required_client_id
from api.schemas.evaluation import (
    AblationStudyCreateInput,
    ErrorAnalysisInput,
    EvaluationCompareInput,
    EvaluationCreateInput,
    ExportReportRequest,
    OptimizationApprovalInput,
    OptimizationProposalCreateInput,
    OptimizationStudyCreateInput,
    ProposalDecisionInput,
    RobustnessEvaluationInput,
    StatisticalAnalysisInput,
)
from execution.jobs import ExecutionEligibilityError, ExecutionJobManager
from execution.sandbox import SandboxRuntimeUnavailableError, SecurityPolicyViolationError, redact_sensitive_text
from research_core.exceptions import AnalysisNotFoundError, DocumentValidationError, ResearchInputValidationError
from research_core.ownership import OwnershipViolationError
from research_core.services.evaluation import EvaluationRegistry
from research_core.storage.base import StorageSecurityError

router = APIRouter()


def _repository() -> PostgresEvaluationRepository:
    return PostgresEvaluationRepository()


def _registry() -> EvaluationRegistry:
    repo = _repository()
    exec_mgr = ExecutionJobManager(repository=PostgresExecutionRepository(session_factory=repo._session_factory))
    return EvaluationRegistry(repo, execution_manager=exec_mgr)


def _safe_error(exc: Exception) -> str:
    cleaned, _ = redact_sensitive_text(str(exc))
    return cleaned[:400]


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, AnalysisNotFoundError):
        return HTTPException(status_code=404, detail=_safe_error(exc))
    if isinstance(exc, OwnershipViolationError):
        return HTTPException(status_code=403, detail=_safe_error(exc))
    if isinstance(exc, SandboxRuntimeUnavailableError):
        return HTTPException(status_code=503, detail=_safe_error(exc))
    if isinstance(
        exc,
        (
            ExecutionEligibilityError,
            ResearchInputValidationError,
            DocumentValidationError,
            StorageSecurityError,
            SecurityPolicyViolationError,
        ),
    ):
        return HTTPException(status_code=422, detail=_safe_error(exc))
    return HTTPException(status_code=500, detail="Unexpected evaluation service error.")


# ---- Evaluations ----
@router.post("/experiment-runs/{run_id}/evaluations")
def evaluate_experiment_run(
    run_id: str,
    body: EvaluationCreateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().evaluations.evaluate_run(owner_id=owner_id, run_id=run_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/experiment-runs/{run_id}/evaluations")
def list_run_evaluations(
    run_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return {"run_id": run_id, "evaluations": _registry().evaluations.list_run_evaluations(owner_id, run_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/evaluations/{evaluation_id}")
def get_evaluation(
    evaluation_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().evaluations.get_evaluation(owner_id, evaluation_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/evaluations/{evaluation_id}/verify")
def verify_evaluation(
    evaluation_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().evaluations.verify_evaluation(owner_id, evaluation_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Baseline Comparison ----
@router.post("/evaluations/compare")
def compare_evaluations(
    body: EvaluationCompareInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().comparisons.compare(owner_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/evaluations/{evaluation_id}/comparisons")
def list_evaluation_comparisons(
    evaluation_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        reg = _registry()
        ev = reg.evaluations.get_evaluation(owner_id, evaluation_id)
        runs = reg.repository.list_runs_for_experiment(owner_id, ev["experiment_id"])
        eval_ids = [ev["id"]]
        for r in runs:
            for sib in reg.evaluations.list_run_evaluations(owner_id, r["id"]):
                if sib["id"] not in eval_ids:
                    eval_ids.append(sib["id"])
        if len(eval_ids) < 2:
            return {"evaluation_id": evaluation_id, "comparable_conditions": True, "compatibility_warnings": [], "targets": [ev], "metric_matrix": []}
        return reg.comparisons.compare(owner_id, EvaluationCompareInput(evaluation_ids=eval_ids))
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Statistical Analysis ----
@router.post("/evaluations/{evaluation_id}/statistical-analysis")
def create_statistical_analysis(
    evaluation_id: str,
    body: StatisticalAnalysisInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().statistics.run_analysis(
            owner_id=owner_id, candidate_evaluation_id=evaluation_id, payload=body
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/statistical-analyses/{analysis_id}")
def get_statistical_analysis(
    analysis_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().statistics.get_report(owner_id, analysis_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Ablation Studies ----
@router.post("/experiments/{experiment_id}/ablation-studies")
def create_ablation_study(
    experiment_id: str,
    body: AblationStudyCreateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().ablations.create_study(owner_id=owner_id, experiment_id=experiment_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/experiments/{experiment_id}/ablation-studies")
def list_ablation_studies(
    experiment_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return {"experiment_id": experiment_id, "studies": _registry().ablations.list_studies(owner_id, experiment_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/ablation-studies/{study_id}")
def get_ablation_study(
    study_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().ablations.get_study(owner_id, study_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Error Analysis ----
@router.post("/evaluations/{evaluation_id}/error-analysis")
def create_error_analysis(
    evaluation_id: str,
    body: ErrorAnalysisInput = ErrorAnalysisInput(),
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().errors.analyze(owner_id=owner_id, evaluation_id=evaluation_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/error-analysis/{report_id}")
def get_error_analysis(
    report_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().errors.get_report(owner_id, report_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Robustness ----
@router.post("/experiment-runs/{run_id}/robustness-evaluations")
def create_robustness_evaluation(
    run_id: str,
    body: RobustnessEvaluationInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().robustness.evaluate_robustness(owner_id=owner_id, run_id=run_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/robustness-evaluations/{evaluation_id}")
def list_robustness_evaluations(
    evaluation_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return {"evaluation_id": evaluation_id, "robustness_evaluations": _registry().robustness.list_by_evaluation(owner_id, evaluation_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Hyperparameter Optimization ----
@router.post("/experiments/{experiment_id}/optimization-studies")
def create_optimization_study(
    experiment_id: str,
    body: OptimizationStudyCreateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().hpo.create_study(owner_id=owner_id, experiment_id=experiment_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/optimization-studies/{study_id}")
def get_optimization_study(
    study_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().hpo.get_study(owner_id, study_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/optimization-studies/{study_id}/approve")
def approve_optimization_study(
    study_id: str,
    body: OptimizationApprovalInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().hpo.approve_and_submit_trials(owner_id=owner_id, study_id=study_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/optimization-studies/{study_id}/cancel")
def cancel_optimization_study(
    study_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().hpo.cancel_study(owner_id, study_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/optimization-studies/{study_id}/trials")
def list_optimization_trials(
    study_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return {"study_id": study_id, "trials": _registry().hpo.list_trials(owner_id, study_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Model Optimization Proposals ----
@router.post("/evaluations/{evaluation_id}/optimization-proposals")
def create_optimization_proposal(
    evaluation_id: str,
    body: OptimizationProposalCreateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().proposals.create_proposal(owner_id=owner_id, evaluation_id=evaluation_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/evaluations/{evaluation_id}/optimization-proposals")
def list_optimization_proposals(
    evaluation_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return {"evaluation_id": evaluation_id, "proposals": _registry().proposals.list_for_evaluation(owner_id, evaluation_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/optimization-proposals/{proposal_id}/approve")
def approve_optimization_proposal(
    proposal_id: str,
    body: ProposalDecisionInput = ProposalDecisionInput(),
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().proposals.approve_proposal(owner_id=owner_id, proposal_id=proposal_id, decision=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/optimization-proposals/{proposal_id}/reject")
def reject_optimization_proposal(
    proposal_id: str,
    body: ProposalDecisionInput = ProposalDecisionInput(),
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().proposals.reject_proposal(owner_id=owner_id, proposal_id=proposal_id, decision=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Evaluation Reports ----
@router.get("/evaluations/{evaluation_id}/report")
def get_evaluation_report(
    evaluation_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().reports.build_and_save_report(owner_id, evaluation_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/evaluations/{evaluation_id}/report/export")
def export_evaluation_report(
    evaluation_id: str,
    body: ExportReportRequest = ExportReportRequest(),
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().reports.export_report(owner_id, evaluation_id, export_format=body.format)
    except Exception as exc:
        raise _handle_err(exc) from exc
