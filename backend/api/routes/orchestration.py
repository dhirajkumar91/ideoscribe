"""FastAPI routes for Multi-Agent Orchestration, Provider Diagnostics, Paper Batches, and Research Context Handoff."""

from __future__ import annotations

import json
import logging
import threading
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from adapters.persistence.postgres_orchestration import PostgresOrchestrationRepository
from api.client_identity import required_client_id
from execution.sandbox import redact_sensitive_text
from research_core.agents.orchestration import (
    BudgetLimits,
    HierarchicalOrchestrationRunner,
    SpecialistServicesBundle,
)
from research_core.exceptions import (
    AnalysisNotFoundError,
    ProviderConfigurationError,
    ProviderGenerationError,
    ResearchCoreError,
    ResearchInputValidationError,
)
from research_core.ownership import OwnershipViolationError
from research_core.providers.llm.capabilities import list_gateway_capabilities
from research_core.providers.llm.errors import redact_secrets
from research_core.providers.llm.model_router import RoleBasedModelRouter
from research_core.providers.llm.registry import get_provider_registry
from research_core.services.context_handoff import ResearchContextHandoffService
from research_core.services.paper_batch import PaperBatchService
from research_core.services.search_orchestrator import ResearchSearchOrchestrator

logger = logging.getLogger(__name__)
router = APIRouter()


class AgentTaskCreateBody(BaseModel):
    intent: str = Field(default="", max_length=80)
    domain: str = Field(default="general", max_length=80)
    project_id: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)
    input_payload: dict[str, Any] = Field(default_factory=dict)
    context_package_id: str | None = None
    context_package_version: int | None = None
    context_snapshot_digest: str | None = None
    background: bool = False


class PaperBatchCreateBody(BaseModel):
    project_id: str | None = None
    papers: list[dict[str, Any]] = Field(min_length=1, max_length=20)
    max_concurrency: int | None = Field(default=None, ge=1, le=6)
    background: bool = True


class ContextPackageCreateBody(BaseModel):
    project_id: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=400)
    selected_gap_id: str | None = None
    paper_ids: list[str] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)
    file_hashes: list[str] = Field(default_factory=list)
    analysis_report_refs: list[dict[str, Any]] = Field(default_factory=list)
    gap_report_ref: dict[str, Any] | None = None
    supporting_evidence: list[dict[str, Any]] = Field(default_factory=list)
    contradicting_evidence: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    doi_or_url_refs: list[str] = Field(default_factory=list)
    page_references: list[dict[str, Any]] = Field(default_factory=list)
    model_provenance: list[dict[str, Any]] = Field(default_factory=list)
    research_configuration: dict[str, Any] = Field(default_factory=dict)
    refresh_reason: str = Field(default="Develop this research idea context snapshot", max_length=500)


class ContextPackageRefreshBody(BaseModel):
    refresh_reason: str = Field(default="Explicit researcher context refresh", max_length=500)
    analysis_report_refs: list[dict[str, Any]] | None = None
    gap_report_ref: dict[str, Any] | None = None
    supporting_evidence: list[dict[str, Any]] | None = None
    contradicting_evidence: list[dict[str, Any]] | None = None
    citations: list[dict[str, Any]] | None = None


def _repo() -> PostgresOrchestrationRepository:
    return PostgresOrchestrationRepository()


def _runner() -> HierarchicalOrchestrationRunner:
    return HierarchicalOrchestrationRunner(services=SpecialistServicesBundle(orch_repo=_repo()))


def _handoff_service() -> ResearchContextHandoffService:
    return ResearchContextHandoffService(orchestration_repo=_repo())


def _batch_service() -> PaperBatchService:
    return PaperBatchService(orchestration_repo=_repo())


def _safe_err(exc: Exception) -> str:
    cleaned, _ = redact_sensitive_text(redact_secrets(str(exc)))
    return cleaned[:400]


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, AnalysisNotFoundError):
        return HTTPException(status_code=404, detail=_safe_err(exc))
    if isinstance(exc, OwnershipViolationError):
        return HTTPException(status_code=403, detail=_safe_err(exc))
    if isinstance(exc, ProviderConfigurationError):
        return HTTPException(status_code=503, detail=_safe_err(exc))
    if isinstance(exc, ProviderGenerationError):
        diag = exc.diagnostics or {}
        cat = str(diag.get("category") or diag.get("provider_error_classification") or "")
        if cat in {"rate_limited", "quota_exhausted", "daily_quota_exceeded"}:
            return HTTPException(status_code=429, detail=_safe_err(exc))
        if cat in {"provider_timeout", "timeout"}:
            return HTTPException(status_code=504, detail=_safe_err(exc))
        return HTTPException(status_code=503, detail=_safe_err(exc))
    if isinstance(exc, (ResearchInputValidationError, ValidationError, ValueError)):
        return HTTPException(status_code=422, detail=_safe_err(exc))
    if isinstance(exc, ResearchCoreError):
        return HTTPException(status_code=502, detail=_safe_err(exc))
    if isinstance(exc, SQLAlchemyError):
        logger.exception("Orchestration database persistence error")
        return HTTPException(status_code=500, detail="Database operation failed.")
    logger.exception("Unexpected orchestration endpoint error")
    return HTTPException(status_code=500, detail=_safe_err(exc) or "Internal server error.")


# ---- Provider & Model Diagnostics (zero secrets returned) ----
@router.get("/agents/providers")
def list_agent_providers(_client_id: str = Depends(required_client_id)) -> dict[str, Any]:
    reg = get_provider_registry()
    snap = reg.diagnostics_snapshot()
    return {
        "providers": snap["providers"],
        "redis_coordination": snap["redis_coordination"],
        "search_orchestrator": {
            "exa_configured": ResearchSearchOrchestrator().exa.is_configured,
            "brave_configured": ResearchSearchOrchestrator().brave.is_configured,
        },
    }


@router.get("/agents/providers/health")
def get_agent_providers_health(_client_id: str = Depends(required_client_id)) -> dict[str, Any]:
    snap = get_provider_registry().diagnostics_snapshot()
    return {
        "providers": snap["providers"],
        "gateway_health": snap["gateway_health"],
        "gemini_circuit_health": snap["gemini_circuit_health"],
        "quota": snap["quota"],
        "redis_coordination": snap["redis_coordination"],
    }


@router.get("/agents/providers/usage")
def get_agent_providers_usage(
    project_id: str | None = Query(default=None),
    scope: str | None = Query(default=None),
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        reg = get_provider_registry()
        summary = _repo().summarize_provider_usage(
            owner_id=client_id,
            project_id=project_id,
            scope=scope,
        )
        snap = reg.diagnostics_snapshot()
        return {
            **summary,
            "quota": snap["quota"],
            "usage": snap["usage"],
            "redis_coordination": snap["redis_coordination"],
        }
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/agents/models")
def list_agent_models(_client_id: str = Depends(required_client_id)) -> dict[str, Any]:
    return {"models": list_gateway_capabilities()}


@router.get("/agents/roles")
def get_agent_role_assignments(_client_id: str = Depends(required_client_id)) -> dict[str, Any]:
    router_svc = RoleBasedModelRouter(get_provider_registry())
    return {"roles": router_svc.role_table()}


# ---- Hierarchical Orchestration Tasks ----
@router.post("/agents/tasks")
def create_agent_task(
    body: AgentTaskCreateBody,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        runner = _runner()
        if body.background:
            limits = BudgetLimits.from_settings()
            task = runner.services.orch_repo.create_task(
                owner_id=client_id,
                correlation_id=str(uuid4()),
                intent=body.intent or str(body.input_payload.get("intent") or "auto"),
                domain=body.domain,
                project_id=body.project_id,
                idempotency_key=body.idempotency_key,
                input_payload=body.input_payload,
                context_package_id=body.context_package_id,
                context_snapshot_digest=body.context_snapshot_digest,
                token_budget={"max_tokens": limits.max_tokens},
                execution_budget=limits.to_dict(),
            )
            threading.Thread(
                target=runner.run_task,
                kwargs={
                    "owner_id": client_id,
                    "intent": body.intent,
                    "domain": body.domain,
                    "project_id": body.project_id,
                    "idempotency_key": body.idempotency_key,
                    "input_payload": body.input_payload,
                    "context_package_id": body.context_package_id,
                    "context_package_version": body.context_package_version,
                    "context_snapshot_digest": body.context_snapshot_digest,
                    "existing_task_id": task["id"],
                },
                daemon=True,
                name=f"agent-task-{task['id'][:8]}",
            ).start()
            return task

        return runner.run_task(
            owner_id=client_id,
            intent=body.intent,
            domain=body.domain,
            project_id=body.project_id,
            idempotency_key=body.idempotency_key,
            input_payload=body.input_payload,
            context_package_id=body.context_package_id,
            context_package_version=body.context_package_version,
            context_snapshot_digest=body.context_snapshot_digest,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/agents/tasks/{task_id}")
def get_agent_task(
    task_id: str,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        task = _repo().get_task(client_id, task_id)
        if task is None:
            raise AnalysisNotFoundError("Agent task was not found.")
        return task
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/agents/tasks/{task_id}/cancel")
def cancel_agent_task(
    task_id: str,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        return _repo().request_cancel_task(client_id, task_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/agents/tasks/{task_id}/events")
def get_agent_task_events(
    task_id: str,
    after_seq: int = Query(default=0, ge=0),
    stream: bool = Query(default=False),
    client_id: str = Depends(required_client_id),
):
    try:
        repo = _repo()
        task = repo.get_task(client_id, task_id)
        if task is None:
            raise AnalysisNotFoundError("Agent task was not found.")
        events = repo.list_task_events(client_id, task_id, after_seq=after_seq)
        if not stream:
            return {"task_id": task_id, "status": task["status"], "events": events}

        def sse():
            for ev in events:
                yield f"event: {ev['event_type']}\ndata: {json.dumps(ev['payload'], ensure_ascii=False, default=str)}\n\n"

        return StreamingResponse(
            sse(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Multi-Paper Batch Processing ----
@router.post("/paper-batches")
def create_paper_batch(
    body: PaperBatchCreateBody,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        return _batch_service().submit_and_run_batch(
            owner_id=client_id,
            papers=body.papers,
            project_id=body.project_id,
            max_concurrency=body.max_concurrency,
            background=body.background,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/paper-batches/{batch_id}")
def get_paper_batch(
    batch_id: str,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        batch = _repo().get_batch(client_id, batch_id)
        if batch is None:
            raise AnalysisNotFoundError("Paper analysis batch was not found.")
        return batch
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/paper-batches/{batch_id}/cancel")
def cancel_paper_batch(
    batch_id: str,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        return _repo().cancel_batch(client_id, batch_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Immutable Versioned Research Context Packages ----
@router.post("/research-context/packages")
def create_context_package(
    body: ContextPackageCreateBody,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        return _handoff_service().create_package(
            owner_id=client_id,
            project_id=body.project_id,
            title=body.title,
            selected_gap_id=body.selected_gap_id,
            paper_ids=body.paper_ids,
            document_ids=body.document_ids,
            file_hashes=body.file_hashes,
            analysis_report_refs=body.analysis_report_refs,
            gap_report_ref=body.gap_report_ref,
            supporting_evidence=body.supporting_evidence,
            contradicting_evidence=body.contradicting_evidence,
            citations=body.citations,
            doi_or_url_refs=body.doi_or_url_refs,
            page_references=body.page_references,
            model_provenance=body.model_provenance,
            research_configuration=body.research_configuration,
            refresh_reason=body.refresh_reason,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/research-context/packages/{package_id}")
def get_context_package(
    package_id: str,
    version: int | None = Query(default=None, ge=1),
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        return _handoff_service().get_package(client_id, package_id, version_number=version)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/research-context/packages/{package_id}/versions")
def list_context_package_versions(
    package_id: str,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        pkg = _handoff_service().get_package(client_id, package_id)
        return {
            "package_id": pkg["id"],
            "current_version_number": pkg["current_version_number"],
            "latest_digest": pkg["latest_digest"],
            "versions": pkg["versions"],
        }
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/research-context/packages/{package_id}/refresh")
def refresh_context_package(
    package_id: str,
    body: ContextPackageRefreshBody,
    client_id: str = Depends(required_client_id),
) -> dict[str, Any]:
    try:
        return _handoff_service().refresh_package(
            owner_id=client_id,
            package_id=package_id,
            refresh_reason=body.refresh_reason,
            analysis_report_refs=body.analysis_report_refs,
            gap_report_ref=body.gap_report_ref,
            supporting_evidence=body.supporting_evidence,
            contradicting_evidence=body.contradicting_evidence,
            citations=body.citations,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc
