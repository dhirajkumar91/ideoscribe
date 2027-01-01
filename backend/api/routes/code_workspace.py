"""Owner-scoped Phase 5 Code Generation & Editable Research Workspace endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from adapters.persistence.postgres_code_workspace import PostgresCodeWorkspaceRepository
from api.client_identity import required_client_id
from auth.ai_limit import check_daily_ai_limit
from api.schemas.code_workspace import (
    ApproveCodeProjectRequest,
    CreateWorkspaceFileRequest,
    EditWorkspaceFileRequest,
    GenerateCodeRequest,
)
from execution.code_workspace.project_manager import CodeWorkspaceProjectManager
from research_core.config import PlatformSettings
from research_core.exceptions import (
    AnalysisNotFoundError,
    DocumentValidationError,
    ResearchInputValidationError,
)
from research_core.ownership import OwnershipViolationError
from research_core.providers.llm.base import LLMProvider
from research_core.providers.llm.routed_provider import get_routed_llm_provider
from research_core.services.code_generation import CodeGenerationService
from research_core.storage.base import StorageSecurityError

router = APIRouter()


def _repository() -> PostgresCodeWorkspaceRepository:
    return PostgresCodeWorkspaceRepository()


def _workspace_manager() -> CodeWorkspaceProjectManager:
    return CodeWorkspaceProjectManager()


def _llm_provider() -> LLMProvider:
    check_daily_ai_limit()
    return get_routed_llm_provider(role="coding_agent", requires_structured_output=False)


def _service(*, with_llm: bool = False) -> CodeGenerationService:
    return CodeGenerationService(
        _repository(),
        workspace_manager=_workspace_manager(),
        provider=_llm_provider() if with_llm else None,
    )


@router.post("/model-designs/{model_design_id}/generate-code")
def generate_code_for_model(
    model_design_id: str,
    body: GenerateCodeRequest = GenerateCodeRequest(),
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.generate_from_approved_model(
            owner_id=owner_id,
            model_design_id=model_design_id,
            project_name=body.project_name,
            dataset_split_id=body.dataset_split_id,
            framework_version=body.framework_version,
            task_type=body.task_type,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ResearchInputValidationError, DocumentValidationError, StorageSecurityError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/projects/{project_id}/code-projects")
def list_project_code_projects(
    project_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return {"items": service.list_code_projects(owner_id=owner_id, project_id=project_id)}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/code-projects/{code_project_id}")
def get_code_project(
    code_project_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.get_code_project(owner_id=owner_id, code_project_id=code_project_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/code-projects/{code_project_id}/files")
def list_code_project_files(
    code_project_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return {"items": service.list_files(owner_id=owner_id, code_project_id=code_project_id)}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except StorageSecurityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/code-projects/{code_project_id}/files")
def add_code_project_file(
    code_project_id: str,
    body: CreateWorkspaceFileRequest,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.edit_file(
            owner_id=owner_id,
            code_project_id=code_project_id,
            file_path=body.relative_path,
            content=body.content,
            change_summary=body.change_summary,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (StorageSecurityError, DocumentValidationError, ResearchInputValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/code-projects/{code_project_id}/files/{file_path:path}")
def read_code_project_file(
    code_project_id: str,
    file_path: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.read_file(owner_id=owner_id, code_project_id=code_project_id, file_path=file_path)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (StorageSecurityError, DocumentValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/code-projects/{code_project_id}/files/{file_path:path}")
def edit_code_project_file(
    code_project_id: str,
    file_path: str,
    body: EditWorkspaceFileRequest,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.edit_file(
            owner_id=owner_id,
            code_project_id=code_project_id,
            file_path=file_path,
            content=body.content,
            change_summary=body.change_summary,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (StorageSecurityError, DocumentValidationError, ResearchInputValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/code-projects/{code_project_id}/validate")
def validate_code_project_endpoint(
    code_project_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.validate_project(owner_id=owner_id, code_project_id=code_project_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/code-projects/{code_project_id}/repair-proposal")
def propose_code_repair(
    code_project_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=True)
    try:
        return service.propose_repair(owner_id=owner_id, code_project_id=code_project_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ResearchInputValidationError, StorageSecurityError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/code-projects/{code_project_id}/versions")
def list_code_project_versions(
    code_project_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return {"items": service.list_versions(owner_id=owner_id, code_project_id=code_project_id)}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/code-projects/{code_project_id}/versions/{version_id}/compare")
def compare_code_project_versions(
    code_project_id: str,
    version_id: str,
    target_version_id: str = Query(...),
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.compare_versions(
            owner_id=owner_id,
            code_project_id=code_project_id,
            base_version_id=version_id,
            target_version_id=target_version_id,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/code-projects/{code_project_id}/versions/{version_id}/restore")
def restore_code_project_version(
    code_project_id: str,
    version_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.restore_version(
            owner_id=owner_id,
            code_project_id=code_project_id,
            version_id=version_id,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/code-projects/{code_project_id}/approve")
def approve_code_project(
    code_project_id: str,
    body: ApproveCodeProjectRequest = ApproveCodeProjectRequest(),
    owner_id: str = Depends(required_client_id),
):
    service = _service(with_llm=False)
    try:
        return service.approve_code_project(
            owner_id=owner_id,
            code_project_id=code_project_id,
            review_notes=body.review_notes,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
