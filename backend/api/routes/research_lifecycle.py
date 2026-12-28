"""Owner-scoped Phase 1 Research Lifecycle endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from adapters.persistence.postgres_lifecycle import PostgresLifecycleRepository
from api.client_identity import required_client_id
from auth.ai_limit import check_daily_ai_limit
from api.schemas.research_lifecycle import (
    GapVerifyRequest,
    HypothesisCreateRequest,
    HypothesisPatchRequest,
    MethodologyCreateRequest,
    MethodologyPatchRequest,
    SolutionDesignCreateRequest,
    SolutionDesignPatchRequest,
)
from research_core.config import PlatformSettings
from research_core.exceptions import (
    AnalysisParsingError,
    ResearchCoreError,
    ResearchInputValidationError,
)
from research_core.ownership import (
    OwnershipContext,
    OwnershipViolationError,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.providers.llm.base import LLMProvider
from research_core.providers.llm.routed_provider import get_routed_llm_provider
from research_core.schemas.lifecycle import (
    GapVerificationReportData,
    HypothesisData,
    MethodologyData,
    SolutionDesignData,
)
from research_core.services.gap_development import VerifiedGapEligibilityService
from research_core.services.gap_verification import GapVerificationService
from research_core.services.hypothesis import HypothesisService
from research_core.services.methodology import MethodologyService
from research_core.services.solution_design import SolutionDesignService

router = APIRouter()


def _repository() -> PostgresLifecycleRepository:
    return PostgresLifecycleRepository()


def _llm_provider(role: str = "research_supervisor") -> LLMProvider:
    return get_routed_llm_provider(role=role, requires_structured_output=True)


_DEFAULT_LLM_PROVIDER = _llm_provider


def _service_provider(role: str) -> LLMProvider:
    if _llm_provider is not _DEFAULT_LLM_PROVIDER:
        return _llm_provider()
    return _llm_provider(role)


def _gap_verification_service() -> GapVerificationService:
    return GapVerificationService(_service_provider("gap_researcher"))


def _hypothesis_service() -> HypothesisService:
    return HypothesisService(_service_provider("development_planner"))


def _solution_design_service() -> SolutionDesignService:
    return SolutionDesignService(_service_provider("development_planner"))


def _methodology_service() -> MethodologyService:
    return MethodologyService(_service_provider("methodology_agent"))


def _require_project(repo: PostgresLifecycleRepository, owner_id: str, project_id: str) -> dict:
    project = repo.resolve_project(owner_id, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project was not found for this user.")
    ctx = OwnershipContext(owner_id=owner_id, project_id=project["id"], scope="project")
    try:
        authorize_resource_access(
            ctx,
            ResourceOwnershipRecord(
                resource_id=project["id"],
                resource_type="project",
                owner_id=project["owner_id"],
                project_id=project["id"],
            ),
        )
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return project


def _authorize_entity(owner_id: str, entity: dict | None, *, not_found_detail: str) -> dict:
    if entity is None:
        raise HTTPException(status_code=404, detail=not_found_detail)
    ctx = OwnershipContext(owner_id=owner_id, project_id=entity["project_id"], scope="project")
    try:
        authorize_resource_access(
            ctx,
            ResourceOwnershipRecord(
                resource_id=entity["id"],
                resource_type="project",
                owner_id=entity["owner_id"],
                project_id=entity["project_id"],
            ),
        )
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return entity


@router.post("/projects/{project_id}/gaps/{gap_id}/verify")
def verify_project_gap(
    project_id: str,
    gap_id: str,
    body: GapVerifyRequest,
    owner_id: str = Depends(required_client_id),
):
    repo = _repository()
    project = _require_project(repo, owner_id, project_id)
    ctx = OwnershipContext(owner_id=owner_id, project_id=project["id"], scope="project")
    check_daily_ai_limit()
    service = _gap_verification_service()
    try:
        report = service.verify(
            {
                "project_id": project["id"],
                "gap_id": gap_id,
                **body.model_dump(),
            },
            owner_id=owner_id,
            ownership_context=ctx,
        )
        return repo.save_verification_report(report)
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (AnalysisParsingError, ResearchCoreError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/projects/{project_id}/gaps/{gap_id}/verification")
def get_project_gap_verification(
    project_id: str,
    gap_id: str,
    owner_id: str = Depends(required_client_id),
):
    repo = _repository()
    project = _require_project(repo, owner_id, project_id)
    report = repo.get_latest_verification_report(owner_id, project["id"], gap_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Gap verification report was not found.")
    return report


@router.post("/projects/{project_id}/hypotheses")
def create_project_hypothesis(
    project_id: str,
    body: HypothesisCreateRequest,
    owner_id: str = Depends(required_client_id),
):
    repo = _repository()
    project = _require_project(repo, owner_id, project_id)
    ctx = OwnershipContext(owner_id=owner_id, project_id=project["id"], scope="project")
    service = _hypothesis_service()
    try:
        eligible = VerifiedGapEligibilityService(
            session_factory=repo._session_factory
        ).verify_optional_gap_reference(
            owner_id,
            project["id"],
            research_gap_id=body.research_gap_id,
            finalized_snapshot_id=body.finalized_snapshot_id,
            source_gap_id=body.source_gap_id,
        )
        if body.mode == "generate":
            check_daily_ai_limit()
            verification = repo.get_latest_verification_report(owner_id, project["id"], body.source_gap_id)
            gap_title = body.gap_title or (
                eligible.snapshot["title"]
                if eligible
                else (verification["gap_title"] if verification else body.source_gap_id)
            )
            gap_desc = body.gap_description or (
                eligible.snapshot["description"]
                if eligible
                else (verification["gap_description"] if verification else "")
            )
            if not gap_desc.strip():
                raise ResearchInputValidationError(
                    "gap_description is required when no verification report is available for the gap."
                )
            generated = service.generate_hypotheses(
                project_id=project["id"],
                owner_id=owner_id,
                source_gap_id=body.source_gap_id,
                gap_title=gap_title,
                gap_description=gap_desc,
                verification_report=verification,
                snapshot_context=(
                    {
                        "snapshot_id": eligible.finalized_snapshot_id,
                        "snapshot_digest": eligible.snapshot_digest,
                        "research_gap_id": eligible.gap_id,
                        "gap_version_id": eligible.gap_version_id,
                        **(eligible.snapshot or {}),
                    }
                    if eligible
                    else None
                ),
                count=body.count,
                ownership_context=ctx,
            )
            if eligible is not None:
                generated = [
                    item.model_copy(
                        update={
                            "research_gap_id": eligible.gap_id,
                            "gap_version_id": eligible.gap_version_id,
                            "finalized_snapshot_id": eligible.finalized_snapshot_id,
                            "snapshot_digest": eligible.snapshot_digest,
                            "development_workspace_id": body.development_workspace_id,
                        }
                    )
                    for item in generated
                ]
            saved = [repo.save_hypothesis(item) for item in generated]
            return {"items": saved}

        created = service.create_hypothesis(
            {
                "project_id": project["id"],
                "source_gap_id": body.source_gap_id,
                "research_gap_id": eligible.gap_id if eligible else body.research_gap_id,
                "gap_version_id": eligible.gap_version_id if eligible else body.gap_version_id,
                "finalized_snapshot_id": eligible.finalized_snapshot_id if eligible else body.finalized_snapshot_id,
                "snapshot_digest": eligible.snapshot_digest if eligible else None,
                "development_workspace_id": body.development_workspace_id,
                "verification_report_id": body.verification_report_id,
                "title": body.title,
                "problem_statement": body.problem_statement,
                "hypothesis_statement": body.hypothesis_statement,
                "expected_outcome": body.expected_outcome,
                "measurable_variables": body.measurable_variables,
                "assumptions": body.assumptions,
                "validation_criteria": body.validation_criteria,
                "status": body.status,
            },
            owner_id=owner_id,
            ownership_context=ctx,
        )
        return repo.save_hypothesis(created)
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (AnalysisParsingError, ResearchCoreError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/projects/{project_id}/hypotheses")
def list_project_hypotheses(
    project_id: str,
    gap_id: str | None = Query(default=None),
    owner_id: str = Depends(required_client_id),
):
    repo = _repository()
    project = _require_project(repo, owner_id, project_id)
    return {"items": repo.list_hypotheses(owner_id, project["id"], gap_id=gap_id)}


@router.get("/hypotheses/{hypothesis_id}")
def get_hypothesis(hypothesis_id: str, owner_id: str = Depends(required_client_id)):
    repo = _repository()
    row = repo.get_hypothesis(owner_id, hypothesis_id)
    return _authorize_entity(owner_id, row, not_found_detail="Hypothesis was not found.")


@router.patch("/hypotheses/{hypothesis_id}")
def patch_hypothesis(
    hypothesis_id: str,
    body: HypothesisPatchRequest,
    owner_id: str = Depends(required_client_id),
):
    repo = _repository()
    existing_dict = _authorize_entity(
        owner_id,
        repo.get_hypothesis(owner_id, hypothesis_id),
        not_found_detail="Hypothesis was not found.",
    )
    existing = HypothesisData.model_validate(existing_dict)
    ctx = OwnershipContext(owner_id=owner_id, project_id=existing.project_id, scope="project")
    service = _hypothesis_service()
    try:
        updated = service.apply_update(existing, body.model_dump(exclude_unset=True), ownership_context=ctx)
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    saved = repo.update_hypothesis(owner_id, hypothesis_id, updated)
    if saved is None:
        raise HTTPException(status_code=404, detail="Hypothesis was not found.")
    return saved


@router.post("/hypotheses/{hypothesis_id}/solution-designs")
def create_solution_designs(
    hypothesis_id: str,
    body: SolutionDesignCreateRequest,
    owner_id: str = Depends(required_client_id),
):
    repo = _repository()
    hyp_dict = _authorize_entity(
        owner_id,
        repo.get_hypothesis(owner_id, hypothesis_id),
        not_found_detail="Hypothesis was not found.",
    )
    hypothesis = HypothesisData.model_validate(hyp_dict)
    ctx = OwnershipContext(owner_id=owner_id, project_id=hypothesis.project_id, scope="project")
    service = _solution_design_service()
    try:
        if body.mode == "generate":
            check_daily_ai_limit()
            generated = service.generate_solutions(
                hypothesis,
                domain_id=body.domain_id,
                strategies=list(body.strategies) if body.strategies else None,
                ownership_context=ctx,
            )
            saved = [repo.save_solution_design(item) for item in generated]
            return {"items": saved}

        created = service.create_solution(
            {
                "project_id": hypothesis.project_id,
                "hypothesis_id": hypothesis.id,
                "title": body.title,
                "model_strategy": body.model_strategy,
                "pretrained_justification": body.pretrained_justification,
                "research_problem": body.research_problem,
                "proposed_approach": body.proposed_approach,
                "technical_reasoning": body.technical_reasoning,
                "expected_advantages": body.expected_advantages,
                "limitations": body.limitations,
                "implementation_complexity": body.implementation_complexity,
                "dataset_requirements": body.dataset_requirements,
                "computational_requirements": body.computational_requirements,
                "evaluation_metrics": body.evaluation_metrics,
                "relevant_literature": body.relevant_literature,
                "unresolved_questions": body.unresolved_questions,
                "status": body.status,
            },
            owner_id=owner_id,
            ownership_context=ctx,
        )
        return repo.save_solution_design(created)
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (AnalysisParsingError, ResearchCoreError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/hypotheses/{hypothesis_id}/solution-designs")
def list_solution_designs(hypothesis_id: str, owner_id: str = Depends(required_client_id)):
    repo = _repository()
    _authorize_entity(
        owner_id,
        repo.get_hypothesis(owner_id, hypothesis_id),
        not_found_detail="Hypothesis was not found.",
    )
    return {"items": repo.list_solution_designs(owner_id, hypothesis_id)}


@router.patch("/solution-designs/{solution_id}")
def patch_solution_design(
    solution_id: str,
    body: SolutionDesignPatchRequest,
    owner_id: str = Depends(required_client_id),
):
    repo = _repository()
    existing_dict = _authorize_entity(
        owner_id,
        repo.get_solution_design(owner_id, solution_id),
        not_found_detail="Solution design was not found.",
    )
    existing = SolutionDesignData.model_validate(existing_dict)
    ctx = OwnershipContext(owner_id=owner_id, project_id=existing.project_id, scope="project")
    service = _solution_design_service()
    try:
        updated = service.apply_update(existing, body.model_dump(exclude_unset=True), ownership_context=ctx)
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    saved = repo.update_solution_design(owner_id, solution_id, updated)
    if saved is None:
        raise HTTPException(status_code=404, detail="Solution design was not found.")
    return saved


@router.post("/solution-designs/{solution_id}/methodology")
def create_methodology_for_solution(
    solution_id: str,
    body: MethodologyCreateRequest,
    owner_id: str = Depends(required_client_id),
):
    repo = _repository()
    sol_dict = _authorize_entity(
        owner_id,
        repo.get_solution_design(owner_id, solution_id),
        not_found_detail="Solution design was not found.",
    )
    solution = SolutionDesignData.model_validate(sol_dict)
    ctx = OwnershipContext(owner_id=owner_id, project_id=solution.project_id, scope="project")
    service = _methodology_service()
    try:
        if body.mode == "generate":
            check_daily_ai_limit()
            built = service.generate_methodology(solution, ownership_context=ctx)
        else:
            built = service.create_methodology(
                {
                    "project_id": solution.project_id,
                    "solution_design_id": solution.id,
                    **body.model_dump(exclude={"mode"}),
                },
                owner_id=owner_id,
                solution_design=solution,
                ownership_context=ctx,
            )
        return repo.save_or_replace_methodology(built)
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (AnalysisParsingError, ResearchCoreError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/solution-designs/{solution_id}/methodology")
def get_methodology_for_solution(solution_id: str, owner_id: str = Depends(required_client_id)):
    repo = _repository()
    _authorize_entity(
        owner_id,
        repo.get_solution_design(owner_id, solution_id),
        not_found_detail="Solution design was not found.",
    )
    methodology = repo.get_methodology_for_solution(owner_id, solution_id)
    if methodology is None:
        raise HTTPException(status_code=404, detail="Methodology was not found for this solution design.")
    return methodology


@router.patch("/methodologies/{methodology_id}")
def patch_methodology(
    methodology_id: str,
    body: MethodologyPatchRequest,
    owner_id: str = Depends(required_client_id),
):
    repo = _repository()
    existing_dict = _authorize_entity(
        owner_id,
        repo.get_methodology(owner_id, methodology_id),
        not_found_detail="Methodology was not found.",
    )
    existing = MethodologyData.model_validate(existing_dict)
    ctx = OwnershipContext(owner_id=owner_id, project_id=existing.project_id, scope="project")
    service = _methodology_service()
    try:
        updated = service.apply_update(existing, body.model_dump(exclude_unset=True), ownership_context=ctx)
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    saved = repo.update_methodology(owner_id, methodology_id, updated)
    if saved is None:
        raise HTTPException(status_code=404, detail="Methodology was not found.")
    return saved
