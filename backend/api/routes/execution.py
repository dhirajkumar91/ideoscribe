"""Owner-scoped Phase 6 Sandboxed Model Execution API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from adapters.persistence.postgres_execution import PostgresExecutionRepository
from api.client_identity import required_client_id
from api.schemas.execution import CancelExecutionRequest, RetryExecutionRequest, SubmitExecutionRequest
from execution.jobs import ExecutionEligibilityError, ExecutionJobManager
from execution.sandbox import SandboxRuntimeUnavailableError, SecurityPolicyViolationError, redact_sensitive_text
from research_core.exceptions import AnalysisNotFoundError, DocumentValidationError, ResearchInputValidationError
from research_core.ownership import OwnershipViolationError
from research_core.storage.base import StorageSecurityError

router = APIRouter()


def _repository() -> PostgresExecutionRepository:
    return PostgresExecutionRepository()


def _manager() -> ExecutionJobManager:
    return ExecutionJobManager(repository=_repository())


def _safe_error(exc: Exception) -> str:
    cleaned, _ = redact_sensitive_text(str(exc))
    return cleaned[:400]


@router.post("/code-projects/{code_project_id}/executions")
def submit_execution(
    code_project_id: str,
    body: SubmitExecutionRequest,
    owner_id: str = Depends(required_client_id),
):
    manager = _manager()
    try:
        return manager.submit_job(owner_id=owner_id, code_project_id=code_project_id, request=body)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=_safe_error(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=_safe_error(exc)) from exc
    except SandboxRuntimeUnavailableError as exc:
        raise HTTPException(status_code=503, detail=_safe_error(exc)) from exc
    except (
        ExecutionEligibilityError,
        ResearchInputValidationError,
        DocumentValidationError,
        StorageSecurityError,
        SecurityPolicyViolationError,
    ) as exc:
        raise HTTPException(status_code=422, detail=_safe_error(exc)) from exc


@router.get("/projects/{project_id}/executions")
def list_project_executions(
    project_id: str,
    owner_id: str = Depends(required_client_id),
):
    manager = _manager()
    try:
        jobs = manager.list_project_jobs(owner_id, project_id)
        return {"project_id": project_id, "executions": jobs}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=_safe_error(exc)) from exc


@router.get("/executions/{execution_id}")
def get_execution(
    execution_id: str,
    owner_id: str = Depends(required_client_id),
):
    manager = _manager()
    try:
        return manager.get_job(owner_id, execution_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=_safe_error(exc)) from exc


@router.post("/executions/{execution_id}/cancel")
def cancel_execution(
    execution_id: str,
    body: CancelExecutionRequest = CancelExecutionRequest(),
    owner_id: str = Depends(required_client_id),
):
    manager = _manager()
    try:
        return manager.cancel_job(owner_id, execution_id, reason=body.reason)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=_safe_error(exc)) from exc
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=_safe_error(exc)) from exc


@router.get("/executions/{execution_id}/logs")
def get_execution_logs(
    execution_id: str,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    owner_id: str = Depends(required_client_id),
):
    manager = _manager()
    try:
        return manager.list_logs(owner_id, execution_id, after_seq=after_seq, limit=limit)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=_safe_error(exc)) from exc


@router.get("/executions/{execution_id}/events")
def get_execution_events(
    execution_id: str,
    owner_id: str = Depends(required_client_id),
):
    manager = _manager()
    try:
        events = manager.list_events(owner_id, execution_id)
        return {"execution_id": execution_id, "events": events}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=_safe_error(exc)) from exc


@router.get("/executions/{execution_id}/artifacts")
def get_execution_artifacts(
    execution_id: str,
    owner_id: str = Depends(required_client_id),
):
    manager = _manager()
    try:
        return manager.list_artifacts(owner_id, execution_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=_safe_error(exc)) from exc


@router.get("/executions/{execution_id}/artifacts/{artifact_id}/download")
def download_execution_artifact(
    execution_id: str,
    artifact_id: str,
    owner_id: str = Depends(required_client_id),
):
    manager = _manager()
    try:
        downloaded = manager.download_artifact(owner_id, execution_id, artifact_id)
        return Response(
            content=downloaded["content"],
            media_type=downloaded["media_type"],
            headers={
                "Content-Disposition": f'attachment; filename="{downloaded["filename"]}"',
                "X-Artifact-SHA256": downloaded["sha256"],
            },
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=_safe_error(exc)) from exc
    except (StorageSecurityError, SecurityPolicyViolationError) as exc:
        raise HTTPException(status_code=422, detail=_safe_error(exc)) from exc


@router.get("/execution-capabilities")
def get_execution_capabilities(
    owner_id: str = Depends(required_client_id),
):
    _ = owner_id
    return _manager().get_capabilities()


@router.get("/execution-resources")
def get_execution_resources(
    owner_id: str = Depends(required_client_id),
):
    _ = owner_id
    return _manager().get_resources()


@router.post("/executions/{execution_id}/retry")
def retry_execution(
    execution_id: str,
    body: RetryExecutionRequest = RetryExecutionRequest(),
    owner_id: str = Depends(required_client_id),
):
    manager = _manager()
    try:
        return manager.retry_job(owner_id, execution_id, gpu_confirmed=body.gpu_confirmed)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=_safe_error(exc)) from exc
    except SandboxRuntimeUnavailableError as exc:
        raise HTTPException(status_code=503, detail=_safe_error(exc)) from exc
    except (
        ExecutionEligibilityError,
        ResearchInputValidationError,
        DocumentValidationError,
        StorageSecurityError,
        SecurityPolicyViolationError,
    ) as exc:
        raise HTTPException(status_code=422, detail=_safe_error(exc)) from exc
