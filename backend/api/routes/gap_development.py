"""Owner-scoped API endpoints for the Verified Gap Development Workspace (Stages 1-7)."""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from adapters.persistence.postgres_gap_development import PostgresGapDevelopmentRepository
from api.client_identity import required_client_id
from auth.ai_limit import check_daily_ai_limit
from api.schemas.evaluation import EvaluationCreateInput
from execution.jobs import ExecutionEligibilityError
from execution.sandbox import SandboxRuntimeUnavailableError, SecurityPolicyViolationError, redact_sensitive_text
from research_core.exceptions import (
    AnalysisNotFoundError,
    AnalysisParsingError,
    DocumentValidationError,
    ProviderConfigurationError,
    ProviderGenerationError,
    ResearchCoreError,
    ResearchInputValidationError,
)
from research_core.ownership import OwnershipViolationError
from research_core.providers.llm.base import LLMProvider
from research_core.providers.llm.routed_provider import get_routed_llm_provider
from research_core.schemas.experiment_tracking import (
    ExperimentCreateInput,
    ExperimentRunSubmitInput,
)
from research_core.services.gap_development import GapDevelopmentService
from research_core.services.gap_development.service import DuplicateGenerationError
from research_core.storage.base import StorageSecurityError

logger = logging.getLogger(__name__)
router = APIRouter()


def _repo() -> PostgresGapDevelopmentRepository:
    return PostgresGapDevelopmentRepository()


def _llm_provider(role: str = "development_planner") -> LLMProvider:
    check_daily_ai_limit()
    return get_routed_llm_provider(role=role, requires_structured_output=True)


def _service(*, with_llm: bool = False) -> GapDevelopmentService:
    return GapDevelopmentService(
        _repo(),
        provider=_llm_provider() if with_llm else None,
    )


def _safe_err(exc: Exception) -> str:
    cleaned, _ = redact_sensitive_text(str(exc))
    return cleaned[:400]


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, AnalysisNotFoundError):
        return HTTPException(status_code=404, detail=_safe_err(exc))
    if isinstance(exc, OwnershipViolationError):
        return HTTPException(status_code=403, detail=_safe_err(exc))
    if isinstance(exc, DuplicateGenerationError):
        return HTTPException(status_code=409, detail=_safe_err(exc))
    if isinstance(exc, ProviderConfigurationError):
        logger.warning("Gap development LLM provider not configured: %s", _safe_err(exc))
        return HTTPException(status_code=503, detail=_safe_err(exc))
    if isinstance(exc, ProviderGenerationError):
        diag = exc.diagnostics or {}
        classification = str(diag.get("provider_error_classification") or "")
        http_status = diag.get("http_status")
        corr = exc.correlation_id or diag.get("correlation_id")
        ref = f" (correlation_id={corr})" if corr else ""
        logger.warning(
            "Gap development LLM provider failure classification=%s http_status=%s correlation_id=%s",
            classification,
            http_status,
            corr,
        )
        if classification in {"rate_limited", "daily_quota_exceeded", "circuit_breaker_open"} or http_status == 429:
            # Backups (Groq, OpenAI) were already tried when this reaches here.
            return HTTPException(
                status_code=429,
                detail=(
                    "The AI service has reached its usage limit and the backup AI services could not "
                    f"answer either{ref}. Please try again later."
                ),
            )
        if classification == "timeout" or http_status == 504:
            return HTTPException(
                status_code=504,
                detail=f"Gemini provider request timed out{ref}. Please retry.",
            )
        if classification in {"transient_server_error", "network_or_dns_failure"} or http_status in {502, 503}:
            return HTTPException(
                status_code=503,
                detail=f"Gemini provider is temporarily unavailable ({classification or http_status}){ref}. Please retry.",
            )
        return HTTPException(
            status_code=502,
            detail=f"Gemini provider returned an unusable response ({classification or 'generation_error'}){ref}.",
        )
    if isinstance(exc, SandboxRuntimeUnavailableError):
        return HTTPException(status_code=503, detail=_safe_err(exc))
    if isinstance(exc, ResearchInputValidationError):
        issues = list(getattr(exc, "validation_errors", None) or [])
        safe_issues = [
            {
                "field_path": str(item.get("field_path", "$")),
                "error_type": str(item.get("error_type", "validation_error")),
                "expected": str(item.get("expected", "")),
            }
            for item in issues[:25]
            if isinstance(item, dict)
        ]
        if safe_issues:
            logger.warning(
                "Gap development validation failed message=%s field_paths=%s",
                _safe_err(exc),
                [i["field_path"] for i in safe_issues],
            )
            return HTTPException(
                status_code=422,
                detail={
                    "message": _safe_err(exc),
                    "validation_errors": safe_issues,
                },
            )
        return HTTPException(status_code=422, detail=_safe_err(exc))
    if isinstance(
        exc,
        (
            ExecutionEligibilityError,
            ValidationError,
            DocumentValidationError,
            StorageSecurityError,
            SecurityPolicyViolationError,
        ),
    ):
        return HTTPException(status_code=422, detail=_safe_err(exc))
    if isinstance(exc, AnalysisParsingError):
        issues = list(getattr(exc, "validation_errors", None) or [])
        safe_issues = [
            {
                "field_path": str(item.get("field_path", "$")),
                "error_type": str(item.get("error_type", "validation_error")),
                "expected": str(item.get("expected", "")),
            }
            for item in issues[:25]
            if isinstance(item, dict)
        ]
        category = getattr(exc, "error_category", None) or "schema_validation"
        logger.warning(
            "Gap development parsing failure category=%s retry_attempted=%s field_paths=%s",
            category,
            bool(getattr(exc, "retry_attempted", False)),
            [i["field_path"] for i in safe_issues],
        )
        if safe_issues:
            return HTTPException(
                status_code=502,
                detail={
                    "message": _safe_err(exc),
                    "error_type": "AnalysisParsingError",
                    "category": category,
                    "retry_attempted": bool(getattr(exc, "retry_attempted", False)),
                    "validation_errors": safe_issues,
                },
            )
        return HTTPException(status_code=502, detail=_safe_err(exc))
    if isinstance(exc, ResearchCoreError):
        logger.warning("Gap development core failure: %s", _safe_err(exc))
        return HTTPException(status_code=502, detail=_safe_err(exc))
    if isinstance(exc, SQLAlchemyError):
        logger.exception("Gap development database persistence failure")
        return HTTPException(
            status_code=500,
            detail="Database error while saving development workspace data.",
        )
    logger.exception("Unhandled error in gap development endpoint")
    return HTTPException(status_code=500, detail="Unexpected gap development error.")


# ---- Request Schemas ----
class StageTransitionRequest(BaseModel):
    target_stage: Literal[
        "hypothesis",
        "solution_design",
        "methodology",
        "architecture",
        "experiment_planning",
        "implementation",
        "evaluation",
        "completed",
    ]
    note: str = Field(default="", max_length=1000)


class WorkspaceHypothesisRequest(BaseModel):
    mode: Literal["manual", "generate"] = "manual"
    count: int = Field(default=2, ge=1, le=5)
    idempotency_key: str | None = Field(default=None, max_length=128)
    verification_report_id: str | None = None
    title: str | None = Field(default=None, max_length=300)
    problem_statement: str | None = Field(default=None, max_length=4000)
    hypothesis_statement: str | None = Field(default=None, max_length=4000)
    expected_outcome: str | None = Field(default=None, max_length=4000)
    measurable_variables: list[Any] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    validation_criteria: list[str] = Field(default_factory=list)


class WorkspaceHypothesisPatchRequest(BaseModel):
    title: str | None = None
    problem_statement: str | None = None
    hypothesis_statement: str | None = None
    expected_outcome: str | None = None
    measurable_variables: list[Any] | None = None
    assumptions: list[str] | None = None
    validation_criteria: list[str] | None = None
    status: str | None = None
    review_notes: str | None = None


class WorkspaceSolutionRequest(BaseModel):
    mode: Literal["manual", "generate"] = "manual"
    hypothesis_id: str
    domain_id: str = "general"
    strategies: list[str] | None = None
    title: str | None = None
    model_strategy: str | None = None
    pretrained_justification: str = ""
    research_problem: str | None = None
    proposed_approach: str | None = None
    technical_reasoning: str | None = None
    expected_advantages: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    implementation_complexity: str = "medium"
    dataset_requirements: list[str] = Field(default_factory=list)
    computational_requirements: Any = Field(default_factory=dict)
    evaluation_metrics: list[str] = Field(default_factory=list)
    relevant_literature: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)


class WorkspaceSolutionPatchRequest(BaseModel):
    title: str | None = None
    model_strategy: str | None = None
    pretrained_justification: str | None = None
    proposed_approach: str | None = None
    technical_reasoning: str | None = None
    expected_advantages: list[str] | None = None
    limitations: list[str] | None = None
    implementation_complexity: str | None = None
    dataset_requirements: list[str] | None = None
    computational_requirements: Any = None
    evaluation_metrics: list[str] | None = None
    relevant_literature: list[str] | None = None
    unresolved_questions: list[str] | None = None
    status: str | None = None
    review_notes: str | None = None


class WorkspaceMethodologyRequest(BaseModel):
    mode: Literal["manual", "generate"] = "manual"
    solution_design_id: str
    title: str | None = None
    architecture_description: str | None = None
    component_descriptions: Any = None
    data_preprocessing: Any = None
    dataset_split_strategy: str | None = None
    baseline_methods: list[str] = Field(default_factory=list)
    proposed_method: str | None = None
    training_strategy: str | None = None
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    evaluation_metrics: list[str] = Field(default_factory=list)
    ablation_studies: list[str] = Field(default_factory=list)
    reproducibility_requirements: Any = None
    expected_computational_resources: Any = None
    approve: bool = False


class WorkspaceMethodologyPatchRequest(BaseModel):
    title: str | None = None
    architecture_description: str | None = None
    component_descriptions: Any = None
    data_preprocessing: Any = None
    dataset_split_strategy: str | None = None
    baseline_methods: list[str] | None = None
    proposed_method: str | None = None
    training_strategy: str | None = None
    hyperparameters: dict[str, Any] | None = None
    evaluation_metrics: list[str] | None = None
    ablation_studies: list[str] | None = None
    reproducibility_requirements: Any = None
    expected_computational_resources: Any = None
    change_summary: str | None = None
    approve: bool = False


class WorkspaceArchitectureRequest(BaseModel):
    mode: Literal["manual", "generate"] = "manual"
    architecture_spec: dict[str, Any] | None = None
    solution_id: str | None = None
    methodology_id: str | None = None
    dataset_version_id: str | None = None
    environment_id: str | None = None
    domain_id: str = "general"
    framework: str = "pytorch"
    strategies: list[str] | None = None
    count: int = Field(default=2, ge=1, le=5)


class WorkspaceArchitectureReviewRequest(BaseModel):
    status: Literal["approved", "rejected", "revision_requested"]
    review_notes: str = ""


class WorkspaceExperimentPlanRequest(BaseModel):
    # Dataset and split may be left out to save only the computer, so the code
    # can be test-run on synthetic data before any dataset is uploaded.
    dataset_version_id: str | None = None
    dataset_split_id: str | None = None
    environment_id: str
    mark_completed: bool = True


class WorkspaceCodeGenerateRequest(BaseModel):
    model_design_id: str
    project_name: str | None = None
    dataset_split_id: str | None = None
    framework_version: str | None = None
    task_type: str | None = None


class WorkspaceCodeApproveRequest(BaseModel):
    review_notes: str = ""


# ---- Endpoints ----
@router.post("/gaps/{gap_id}/development/start")
def start_gap_development(
    gap_id: str,
    owner_id: str = Depends(required_client_id),
):
    """Validate all 8 verified-snapshot eligibility conditions and open/create the workspace."""
    try:
        return _service(with_llm=False).start_development(owner_id, gap_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/gaps/{gap_id}/development")
def get_gap_development(
    gap_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).get_workspace_for_gap(owner_id, gap_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/projects/{project_id}/development-workspaces")
def list_project_development_workspaces(
    project_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return {
            "project_id": project_id,
            "workspaces": _service(with_llm=False).list_project_workspaces(owner_id, project_id),
        }
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/development-workspaces/{workspace_id}")
def get_development_workspace(
    workspace_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).get_workspace(owner_id, workspace_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/stage")
def transition_development_stage(
    workspace_id: str,
    body: StageTransitionRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).transition_stage(
            owner_id,
            workspace_id,
            body.target_stage,
            note=body.note,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/hypotheses")
def workspace_create_or_generate_hypotheses(
    workspace_id: str,
    body: WorkspaceHypothesisRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        svc = _service(with_llm=body.mode == "generate")
        if body.mode == "generate":
            return svc.generate_hypotheses(
                owner_id,
                workspace_id,
                count=body.count,
                idempotency_key=body.idempotency_key,
            )
        return svc.create_hypothesis(
            owner_id,
            workspace_id,
            body.model_dump(exclude={"mode", "count"}),
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.patch("/development-workspaces/{workspace_id}/hypotheses/{hypothesis_id}")
def workspace_update_hypothesis(
    workspace_id: str,
    hypothesis_id: str,
    body: WorkspaceHypothesisPatchRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).update_hypothesis(
            owner_id,
            workspace_id,
            hypothesis_id,
            body.model_dump(exclude_none=True),
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/solutions")
def workspace_create_or_generate_solutions(
    workspace_id: str,
    body: WorkspaceSolutionRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        svc = _service(with_llm=body.mode == "generate")
        if body.mode == "generate":
            return svc.generate_solutions(
                owner_id,
                workspace_id,
                body.hypothesis_id,
                domain_id=body.domain_id,
                strategies=body.strategies,
                pretrained_justification=body.pretrained_justification,
            )
        return svc.create_solution(
            owner_id,
            workspace_id,
            body.hypothesis_id,
            body.model_dump(exclude={"mode", "hypothesis_id", "domain_id", "strategies"}),
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.patch("/development-workspaces/{workspace_id}/solutions/{solution_id}")
def workspace_update_solution(
    workspace_id: str,
    solution_id: str,
    body: WorkspaceSolutionPatchRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).update_solution(
            owner_id,
            workspace_id,
            solution_id,
            body.model_dump(exclude_none=True),
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/methodologies")
def workspace_create_or_generate_methodology(
    workspace_id: str,
    body: WorkspaceMethodologyRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        svc = _service(with_llm=body.mode == "generate")
        return svc.create_or_generate_methodology(
            owner_id,
            workspace_id,
            body.solution_design_id,
            mode=body.mode,
            payload=body.model_dump(exclude={"mode"}, exclude_none=True),
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.patch("/development-workspaces/{workspace_id}/methodologies/{methodology_id}")
def workspace_update_methodology(
    workspace_id: str,
    methodology_id: str,
    body: WorkspaceMethodologyPatchRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).update_or_approve_methodology(
            owner_id,
            workspace_id,
            methodology_id,
            body.model_dump(exclude={"approve"}, exclude_none=True),
            approve=body.approve,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/architectures")
def workspace_create_or_generate_architecture(
    workspace_id: str,
    body: WorkspaceArchitectureRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        svc = _service(with_llm=body.mode == "generate")
        return svc.create_or_generate_architecture(
            owner_id,
            workspace_id,
            mode=body.mode,
            architecture_spec=body.architecture_spec,
            solution_id=body.solution_id,
            methodology_id=body.methodology_id,
            dataset_version_id=body.dataset_version_id,
            environment_id=body.environment_id,
            domain_id=body.domain_id,
            framework=body.framework,
            strategies=body.strategies,
            count=body.count,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/architectures/{model_design_id}/review")
def workspace_review_architecture(
    workspace_id: str,
    model_design_id: str,
    body: WorkspaceArchitectureReviewRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).review_architecture(
            owner_id,
            workspace_id,
            model_design_id,
            status=body.status,
            review_notes=body.review_notes,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.put("/development-workspaces/{workspace_id}/experiment-plan")
def workspace_save_experiment_plan(
    workspace_id: str,
    body: WorkspaceExperimentPlanRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).save_experiment_plan(
            owner_id,
            workspace_id,
            dataset_version_id=body.dataset_version_id,
            dataset_split_id=body.dataset_split_id,
            environment_id=body.environment_id,
            mark_completed=body.mark_completed,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/code")
def workspace_generate_code(
    workspace_id: str,
    body: WorkspaceCodeGenerateRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).generate_code(
            owner_id,
            workspace_id,
            body.model_design_id,
            project_name=body.project_name,
            dataset_split_id=body.dataset_split_id,
            framework_version=body.framework_version,
            task_type=body.task_type,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/code/{code_project_id}/approve")
def workspace_approve_code(
    workspace_id: str,
    code_project_id: str,
    body: WorkspaceCodeApproveRequest = WorkspaceCodeApproveRequest(),
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).approve_code_project(
            owner_id,
            workspace_id,
            code_project_id,
            review_notes=body.review_notes,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/experiments")
def workspace_create_experiment(
    workspace_id: str,
    body: ExperimentCreateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).create_experiment(owner_id, workspace_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/experiments/{experiment_id}/runs")
def workspace_submit_experiment_run(
    workspace_id: str,
    experiment_id: str,
    body: ExperimentRunSubmitInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).submit_experiment_run(
            owner_id,
            workspace_id,
            experiment_id,
            body,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/runs/{run_id}/evaluate")
def workspace_evaluate_run(
    workspace_id: str,
    run_id: str,
    body: EvaluationCreateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _service(with_llm=False).evaluate_run(
            owner_id,
            workspace_id,
            run_id,
            body,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc
