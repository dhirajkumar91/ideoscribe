"""Owner-scoped Phase 2 Research Environment Manager endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from adapters.persistence.postgres_environment import PostgresEnvironmentRepository
from api.client_identity import required_client_id
from api.schemas.environments import (
    EnvironmentCreateRequest,
    EnvironmentDetectRequest,
    EnvironmentPatchRequest,
)
from execution.environments.environment_service import ResearchEnvironmentService
from research_core.exceptions import (
    AnalysisNotFoundError,
    ResearchInputValidationError,
)
from research_core.ownership import OwnershipViolationError
from research_core.storage.base import StorageSecurityError

router = APIRouter()


def _repository() -> PostgresEnvironmentRepository:
    return PostgresEnvironmentRepository()


def _service() -> ResearchEnvironmentService:
    return ResearchEnvironmentService(_repository())


@router.post("/environments/detect")
def detect_environment(
    body: EnvironmentDetectRequest,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.detect_environment(
            owner_id=owner_id,
            project_id=body.project_id,
            requested_framework=body.requested_framework,
            requested_device=body.requested_device,
            min_disk_gb=body.min_disk_gb,
            required_python_spec=body.required_python_spec,
            required_packages=body.required_packages,
            storage_overrides=body.storage_overrides,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ResearchInputValidationError, StorageSecurityError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/environments")
def create_environment(
    body: EnvironmentCreateRequest,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.create_environment(
            owner_id=owner_id,
            environment_name=body.environment_name,
            project_id=body.project_id,
            framework=body.framework,
            compute_provider=body.compute_provider,
            device_type=body.device_type,
            min_disk_gb=body.min_disk_gb,
            required_python_spec=body.required_python_spec,
            required_packages=body.required_packages,
            storage_overrides=body.storage_overrides,
            environment_config=body.environment_config,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ResearchInputValidationError, StorageSecurityError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/environments")
def list_environments(
    project_id: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        items = service.list_environments(
            owner_id=owner_id,
            project_id=project_id,
            include_inactive=include_inactive,
        )
        return {"items": items}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/environments/{environment_id}")
def get_environment(
    environment_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.get_environment(owner_id=owner_id, environment_id=environment_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.patch("/environments/{environment_id}")
def update_environment(
    environment_id: str,
    body: EnvironmentPatchRequest,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.update_environment(
            owner_id=owner_id,
            environment_id=environment_id,
            changes=body.model_dump(exclude_unset=True),
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ResearchInputValidationError, StorageSecurityError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/environments/{environment_id}/validate")
def validate_environment(
    environment_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.validate_environment(owner_id=owner_id, environment_id=environment_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/environments/{environment_id}/deactivate")
def deactivate_environment(
    environment_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.deactivate_environment(owner_id=owner_id, environment_id=environment_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
