"""Owner-scoped Phase 4 Model Workspace & Architecture Design endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from adapters.persistence.postgres_model_design import PostgresModelDesignRepository
from api.client_identity import required_client_id
from api.schemas.model_workspace import (
    ModelDesignCompareRequest,
    ModelDesignCreateRequest,
    ModelDesignGenerateRequest,
    ModelDesignPatchRequest,
    ModelDesignReviewRequest,
)
from research_core.config import PlatformSettings
from research_core.exceptions import (
    AnalysisNotFoundError,
    AnalysisParsingError,
    ResearchInputValidationError,
)
from research_core.ownership import OwnershipViolationError
from research_core.providers.llm.gemini import GeminiProvider
from research_core.services.model_management import (
    ModelDesignService,
    create_default_component_registry,
)

router = APIRouter()


def _repository() -> PostgresModelDesignRepository:
    return PostgresModelDesignRepository()


def _llm_provider() -> GeminiProvider:
    llm = PlatformSettings.from_env().llm
    return GeminiProvider(
        model=llm.gemini_model,
        fallback_model=llm.gemini_fallback_model,
        max_retries=llm.max_retries,
        request_interval=llm.min_request_interval,
    )


def _service(*, with_llm: bool = False) -> ModelDesignService:
    return ModelDesignService(
        _repository(),
        provider=_llm_provider() if with_llm else None,
    )


@router.get("/model-components")
def list_architecture_components(
    category: str | None = Query(default=None),
    _owner_id: str = Depends(required_client_id),
):
    registry = create_default_component_registry()
    return {"categories": registry.categories(), "items": registry.list_all(category=category)}


@router.post("/projects/{project_id}/model-designs")
def create_model_design(
    project_id: str,
    body: ModelDesignCreateRequest,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.create_model_design(
            owner_id=owner_id,
            project_id=project_id,
            spec_data=body.architecture_spec,
            dataset_version_id=body.dataset_version_id,
            environment_id=body.environment_id,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/solution-designs/{solution_id}/model-designs/generate")
def generate_model_designs_for_solution(
    solution_id: str,
    body: ModelDesignGenerateRequest = ModelDesignGenerateRequest(),
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=True)
    try:
        items = service.generate_candidates(
            owner_id=owner_id,
            solution_id=solution_id,
            methodology_id=body.methodology_id,
            dataset_version_id=body.dataset_version_id,
            environment_id=body.environment_id,
            domain_id=body.domain_id,
            framework=body.framework,
            strategies=list(body.strategies) if body.strategies else None,
            count=body.count,
        )
        return {"items": items}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AnalysisParsingError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/projects/{project_id}/model-designs")
def list_project_model_designs(
    project_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return {"items": service.list_model_designs(owner_id=owner_id, project_id=project_id)}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/model-designs/{model_design_id}")
def get_model_design(
    model_design_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.get_model_design(owner_id=owner_id, model_design_id=model_design_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.patch("/model-designs/{model_design_id}")
def patch_model_design(
    model_design_id: str,
    body: ModelDesignPatchRequest,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.update_model_design(
            owner_id=owner_id,
            model_design_id=model_design_id,
            updates=body.architecture_spec,
            change_summary=body.change_summary,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/model-designs/{model_design_id}/validate")
def validate_model_design(
    model_design_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.validate_model_design(owner_id=owner_id, model_design_id=model_design_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/model-designs/{model_design_id}/compare")
def compare_model_designs(
    model_design_id: str,
    body: ModelDesignCompareRequest,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.compare_model_designs(
            owner_id=owner_id,
            primary_design_id=model_design_id,
            other_design_ids=body.other_model_design_ids,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/model-designs/{model_design_id}/versions")
def list_model_design_versions(
    model_design_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return {"items": service.list_versions(owner_id=owner_id, model_design_id=model_design_id)}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/model-designs/{model_design_id}/approve")
def approve_model_design(
    model_design_id: str,
    body: ModelDesignReviewRequest = ModelDesignReviewRequest(),
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.review_model_design(
            owner_id=owner_id,
            model_design_id=model_design_id,
            status="approved",
            review_notes=body.review_notes,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/model-designs/{model_design_id}/reject")
def reject_model_design(
    model_design_id: str,
    body: ModelDesignReviewRequest = ModelDesignReviewRequest(),
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.review_model_design(
            owner_id=owner_id,
            model_design_id=model_design_id,
            status="rejected",
            review_notes=body.review_notes,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
