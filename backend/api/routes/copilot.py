"""FastAPI routes for Stage 1-3 AI Research Co-pilot, hybrid search, and versioned revisions."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from adapters.persistence.postgres_copilot import PostgresCopilotRepository
from api.client_identity import required_client_id
from auth.ai_limit import check_daily_ai_limit
from execution.sandbox import redact_sensitive_text
from research_core.exceptions import (
    AnalysisNotFoundError,
    AnalysisParsingError,
    DocumentValidationError,
    ProviderConfigurationError,
    ProviderGenerationError,
    ResearchCoreError,
    ResearchInputValidationError,
    RevisionConflictError,
)
from research_core.ownership import OwnershipViolationError
from research_core.services.copilot import ResearchCopilotService

logger = logging.getLogger(__name__)
router = APIRouter()


class CopilotChatBody(BaseModel):
    message: str = Field(default="", max_length=8000)
    action_key: str | None = Field(default=None, max_length=80)
    enable_web_search: bool | None = None
    generate_revision: bool | None = None


class CopilotRevisionCreateBody(BaseModel):
    instruction: str = Field(default="", max_length=4000)
    include_web_search: bool = False


class RevisionAcceptBody(BaseModel):
    edited_content: dict[str, Any] | None = None
    reviewer_notes: str = Field(default="", max_length=2000)


class RevisionRejectBody(BaseModel):
    reviewer_notes: str = Field(default="", max_length=2000)


def _repo() -> PostgresCopilotRepository:
    return PostgresCopilotRepository()


def _service() -> ResearchCopilotService:
    return ResearchCopilotService(_repo())


def _safe_err(exc: Exception) -> str:
    cleaned, _ = redact_sensitive_text(str(exc))
    return cleaned[:400]


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'), default=str)}\n\n"


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, AnalysisNotFoundError):
        return HTTPException(status_code=404, detail=_safe_err(exc))
    if isinstance(exc, OwnershipViolationError):
        return HTTPException(status_code=403, detail=_safe_err(exc))
    if isinstance(exc, RevisionConflictError):
        return HTTPException(status_code=409, detail=_safe_err(exc))
    if isinstance(exc, ProviderConfigurationError):
        return HTTPException(status_code=503, detail=_safe_err(exc))
    if isinstance(exc, ProviderGenerationError):
        diag = exc.diagnostics or {}
        classification = str(diag.get("provider_error_classification") or "")
        http_status = diag.get("http_status")
        corr = exc.correlation_id or diag.get("correlation_id")
        ref = f" (correlation_id={corr})" if corr else ""
        if classification in {"rate_limited", "daily_quota_exceeded"} or http_status == 429:
            return HTTPException(
                status_code=429,
                detail=f"Gemini provider rate limit or daily quota reached{ref}. Please retry later.",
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
    if isinstance(exc, (ResearchInputValidationError, ValidationError, DocumentValidationError)):
        return HTTPException(status_code=422, detail=_safe_err(exc))
    if isinstance(exc, (AnalysisParsingError, ResearchCoreError)):
        return HTTPException(status_code=502, detail=_safe_err(exc))
    if isinstance(exc, SQLAlchemyError):
        logger.exception("Copilot database persistence failure")
        return HTTPException(status_code=500, detail="Database operation failed.")
    logger.exception("Unexpected Copilot endpoint error")
    return HTTPException(status_code=500, detail=_safe_err(exc) or "Internal server error.")


@router.get("/development-workspaces/{workspace_id}/candidates/{artifact_type}/{artifact_id}/copilot")
def get_candidate_copilot_session(
    workspace_id: str,
    artifact_type: str,
    artifact_id: str,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        return _service().get_session(client_id, workspace_id, artifact_type, artifact_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/candidates/{artifact_type}/{artifact_id}/copilot/reset")
def reset_candidate_copilot_session(
    workspace_id: str,
    artifact_type: str,
    artifact_id: str,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        return _service().reset_conversation(client_id, workspace_id, artifact_type, artifact_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/candidates/{artifact_type}/{artifact_id}/copilot/chat")
def stream_candidate_copilot_chat(
    workspace_id: str,
    artifact_type: str,
    artifact_id: str,
    body: CopilotChatBody,
    client_id: str = Depends(required_client_id),
) -> StreamingResponse:
    if not body.message.strip() and not (body.action_key or "").strip():
        raise HTTPException(status_code=422, detail="Provide a message or quick action_key.")

    check_daily_ai_limit()
    svc = _service()
    # Pre-validate ownership, workspace, and artifact before opening SSE stream
    try:
        svc.repo.load_candidate_bundle(
            owner_id=client_id,
            workspace_id=workspace_id,
            artifact_type=artifact_type,
            artifact_id=artifact_id,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc

    def event_stream():
        try:
            for ev in svc.stream_chat(
                client_id,
                workspace_id,
                artifact_type,
                artifact_id,
                body.message,
                action_key=body.action_key,
                enable_web_search=body.enable_web_search,
                generate_revision=body.generate_revision,
            ):
                yield _sse(ev["event"], ev.get("data") or {})
        except Exception as exc:
            err_http = _handle_err(exc)
            yield _sse("error", {"message": err_http.detail, "status_code": err_http.status_code})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/development-workspaces/{workspace_id}/candidates/{artifact_type}/{artifact_id}/copilot/revisions")
def create_candidate_revision_proposal(
    workspace_id: str,
    artifact_type: str,
    artifact_id: str,
    body: CopilotRevisionCreateBody,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    check_daily_ai_limit()
    try:
        return _service().propose_revision(
            client_id,
            workspace_id,
            artifact_type,
            artifact_id,
            instruction=body.instruction,
            include_web_search=body.include_web_search,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/revisions/{proposal_id}/accept")
def accept_candidate_revision(
    workspace_id: str,
    proposal_id: str,
    body: RevisionAcceptBody,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        return _service().accept_revision(
            client_id,
            workspace_id,
            proposal_id,
            edited_content=body.edited_content,
            reviewer_notes=body.reviewer_notes,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/development-workspaces/{workspace_id}/revisions/{proposal_id}/reject")
def reject_candidate_revision(
    workspace_id: str,
    proposal_id: str,
    body: RevisionRejectBody,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        return _service().reject_revision(
            client_id,
            workspace_id,
            proposal_id,
            reviewer_notes=body.reviewer_notes,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc
