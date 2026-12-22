"""PostgreSQL repository for AgentTask, AgentTaskEvent, PaperAnalysisBatch, and ResearchContextPackage."""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, inspect, or_, select

from database.models.multi_agent import (
    AgentProviderUsage,
    AgentTask,
    AgentTaskEvent,
    PaperAnalysisBatch,
    PaperAnalysisBatchItem,
    ResearchContextPackage,
    ResearchContextPackageVersion,
)
from database.models.research_workspace import (
    ResearchChatMessage,
    ResearchConversation,
    ResearchProject,
)
from database.session import SessionLocal
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.ownership import OwnershipViolationError


def _uuid(val: str | uuid.UUID) -> uuid.UUID:
    return val if isinstance(val, uuid.UUID) else uuid.UUID(str(val))


def _maybe_uuid(val: str | uuid.UUID | None) -> uuid.UUID | None:
    if not val:
        return None
    try:
        return _uuid(val)
    except (ValueError, TypeError):
        return None


def compute_context_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _task_payload(row: AgentTask) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "task_id": str(row.id),
        "correlation_id": row.correlation_id,
        "owner_id": row.owner_id,
        "project_id": str(row.project_id) if row.project_id else None,
        "idempotency_key": row.idempotency_key,
        "intent": row.intent,
        "domain": row.domain,
        "selected_supervisor": row.selected_supervisor,
        "selected_agents": list(row.selected_agents or []),
        "input_payload": dict(row.input_payload or {}),
        "context_package_id": str(row.context_package_id) if row.context_package_id else None,
        "context_snapshot_digest": row.context_snapshot_digest,
        "execution_plan": list(row.execution_plan or []),
        "completed_steps": list(row.completed_steps or []),
        "failed_steps": list(row.failed_steps or []),
        "provider_usage": list(row.provider_usage or []),
        "token_budget": dict(row.token_budget or {}),
        "execution_budget": dict(row.execution_budget or {}),
        "final_result": row.final_result,
        "status": row.status,
        "approval_required": bool(row.approval_required),
        "approval_status": row.approval_status,
        "error_category": row.error_category,
        "error_message": row.error_message,
        "retry_count": int(row.retry_count or 0),
        "cancel_requested": bool(row.cancel_requested),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
    }


def _batch_item_payload(row: PaperAnalysisBatchItem, *, include_paths: bool = False) -> dict[str, Any]:
    payload = {
        "id": str(row.id),
        "batch_id": str(row.batch_id),
        "owner_id": row.owner_id,
        "project_paper_id": str(row.project_paper_id) if row.project_paper_id else None,
        "filename": row.filename,
        "file_hash": row.file_hash,
        "status": row.status,
        "cached_hit": bool(row.cached_hit),
        "analysis_report_id": str(row.analysis_report_id) if row.analysis_report_id else None,
        "provider": row.provider,
        "model": row.model,
        "prompt_version": row.prompt_version,
        "retry_count": int(row.retry_count or 0),
        "error_category": row.error_category,
        "error_message": row.error_message,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
    if include_paths:
        payload["file_path"] = row.file_path
    return payload


def _batch_payload(
    row: PaperAnalysisBatch,
    items: list[PaperAnalysisBatchItem] | None = None,
    *,
    include_paths: bool = False,
) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id) if row.project_id else None,
        "task_id": str(row.task_id) if row.task_id else None,
        "status": row.status,
        "total_papers": int(row.total_papers or 0),
        "cached_count": int(row.cached_count or 0),
        "completed_count": int(row.completed_count or 0),
        "failed_count": int(row.failed_count or 0),
        "max_concurrency": int(row.max_concurrency or 2),
        "gap_analysis_id": str(row.gap_analysis_id) if row.gap_analysis_id else None,
        "configuration": dict(row.configuration or {}),
        "error_summary": row.error_summary,
        "cancel_requested": bool(row.cancel_requested),
        "items": [_batch_item_payload(it, include_paths=include_paths) for it in items] if items is not None else [],
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
    }


def _pkg_version_payload(ver: ResearchContextPackageVersion) -> dict[str, Any]:
    return {
        "id": str(ver.id),
        "package_id": str(ver.package_id),
        "owner_id": ver.owner_id,
        "project_id": str(ver.project_id),
        "version_number": int(ver.version_number),
        "content_checksum": ver.content_checksum,
        "immutable_locked": bool(ver.immutable_locked),
        "payload": dict(ver.payload or {}),
        "refresh_reason": ver.refresh_reason or "",
        "created_at": ver.created_at.isoformat() if ver.created_at else None,
    }


def _pkg_payload(
    row: ResearchContextPackage,
    versions: list[ResearchContextPackageVersion] | None = None,
) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "title": row.title,
        "current_version_number": int(row.current_version_number or 1),
        "latest_version_id": str(row.latest_version_id) if row.latest_version_id else None,
        "latest_digest": row.latest_digest,
        "selected_gap_id": str(row.selected_gap_id) if row.selected_gap_id else None,
        "status": row.status,
        "versions": [_pkg_version_payload(v) for v in versions] if versions is not None else [],
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _provider_label(provider: str) -> str:
    labels = {
        "groq": "Groq",
        "sambanova": "SambaNova",
        "openrouter": "OpenRouter",
        "gemini": "Gemini",
    }
    norm = (provider or "").strip().lower()
    return labels.get(norm, norm.title() if norm else "Unknown")


def _model_display_name(provider: str, model: str) -> str:
    known = {
        "qwen/qwen3.8-27b": "Qwen 3.8 27B",
        "openai/gpt-oss-120b": "GPT-OSS 120B",
        "gpt-oss-120b": "GPT-OSS 120B",
        "gemini-3.8-flash": "Gemini 3.8 Flash",
        "gemini-3.5-flash-lite": "Gemini 3.5 Flash Lite",
    }
    raw = (model or "").strip()
    if raw in known:
        return known[raw]
    tail = raw.split("/")[-1].split(":")[0]
    cleaned = " ".join(part.upper() if part.lower() in {"gpt", "oss", "llm", "ai"} else part.title() for part in tail.replace("-", " ").split())
    if provider.strip().lower() == "sambanova" and "sambanova" not in cleaned.lower():
        return f"SambaNova {cleaned}".strip()
    return cleaned or raw


def _resolve_authorized_project(session, owner_id: str, project_id: str) -> ResearchProject:
    pid_text = str(project_id).strip()
    pid_uuid = _maybe_uuid(pid_text)
    if pid_uuid is not None:
        owned = session.scalar(
            select(ResearchProject).where(
                ResearchProject.owner_id == owner_id,
                or_(ResearchProject.id == pid_uuid, ResearchProject.external_id == pid_text),
            )
        )
        if owned is not None:
            return owned
        foreign = session.scalar(select(ResearchProject.id).where(ResearchProject.id == pid_uuid))
        if foreign is not None:
            raise OwnershipViolationError("You do not have permission to access this project's usage.")
        raise AnalysisNotFoundError("Project was not found for this user.")

    owned = session.scalar(
        select(ResearchProject).where(
            ResearchProject.owner_id == owner_id,
            ResearchProject.external_id == pid_text,
        )
    )
    if owned is not None:
        return owned
    raise AnalysisNotFoundError("Project was not found for this user.")


class PostgresOrchestrationRepository:
    """Owner-scoped durable store for tasks, batches, usage logs, and context packages."""

    def __init__(self, session_factory=SessionLocal) -> None:
        self._session_factory = session_factory

    # ---- Agent Tasks & Events ----
    def create_task(
        self,
        *,
        owner_id: str,
        correlation_id: str,
        intent: str,
        domain: str = "general",
        project_id: str | None = None,
        idempotency_key: str | None = None,
        input_payload: dict[str, Any] | None = None,
        context_package_id: str | None = None,
        context_snapshot_digest: str | None = None,
        token_budget: dict[str, Any] | None = None,
        execution_budget: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        norm_key = (idempotency_key or "").strip()[:128] or None
        with self._session_factory() as session:
            with session.begin():
                if norm_key:
                    existing = session.scalar(
                        select(AgentTask).where(
                            AgentTask.owner_id == owner_id,
                            AgentTask.idempotency_key == norm_key,
                        )
                    )
                    if existing is not None:
                        return _task_payload(existing)
                row = AgentTask(
                    correlation_id=correlation_id,
                    owner_id=owner_id,
                    project_id=_maybe_uuid(project_id),
                    idempotency_key=norm_key,
                    intent=intent,
                    domain=domain or "general",
                    input_payload=dict(input_payload or {}),
                    context_package_id=_maybe_uuid(context_package_id),
                    context_snapshot_digest=context_snapshot_digest,
                    token_budget=dict(token_budget or {}),
                    execution_budget=dict(execution_budget or {}),
                    status="queued",
                )
                session.add(row)
                session.flush()
                return _task_payload(row)

    def get_task(self, owner_id: str, task_id: str) -> dict[str, Any] | None:
        tid = _maybe_uuid(task_id)
        if tid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(AgentTask).where(AgentTask.owner_id == owner_id, AgentTask.id == tid)
            )
            return _task_payload(row) if row is not None else None

    def update_task(
        self,
        owner_id: str,
        task_id: str,
        *,
        status: str | None = None,
        selected_supervisor: str | None = None,
        selected_agents: list[str] | None = None,
        execution_plan: list[dict[str, Any]] | None = None,
        completed_steps: list[str] | None = None,
        failed_steps: list[dict[str, Any]] | None = None,
        provider_usage: list[dict[str, Any]] | None = None,
        final_result: dict[str, Any] | None = None,
        approval_required: bool | None = None,
        approval_status: str | None = None,
        error_category: str | None = None,
        error_message: str | None = None,
        retry_count: int | None = None,
    ) -> dict[str, Any]:
        tid = _uuid(task_id)
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(AgentTask).where(AgentTask.owner_id == owner_id, AgentTask.id == tid)
                )
                if row is None:
                    raise AnalysisNotFoundError("Agent task was not found for this user.")
                if status is not None:
                    row.status = status
                    if status in {"completed", "failed", "cancelled", "partial"}:
                        row.completed_at = now
                if selected_supervisor is not None:
                    row.selected_supervisor = selected_supervisor
                if selected_agents is not None:
                    row.selected_agents = list(selected_agents)
                if execution_plan is not None:
                    row.execution_plan = list(execution_plan)
                if completed_steps is not None:
                    row.completed_steps = list(completed_steps)
                if failed_steps is not None:
                    row.failed_steps = list(failed_steps)
                if provider_usage is not None:
                    row.provider_usage = list(provider_usage)
                if final_result is not None:
                    row.final_result = copy.deepcopy(final_result)
                if approval_required is not None:
                    row.approval_required = approval_required
                if approval_status is not None:
                    row.approval_status = approval_status
                if error_category is not None:
                    row.error_category = error_category
                if error_message is not None:
                    row.error_message = error_message[:2000]
                if retry_count is not None:
                    row.retry_count = int(retry_count)
                row.updated_at = now
                session.flush()
                return _task_payload(row)

    def request_cancel_task(self, owner_id: str, task_id: str) -> dict[str, Any]:
        tid = _maybe_uuid(task_id)
        if tid is None:
            raise AnalysisNotFoundError("Invalid task ID.")
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(AgentTask).where(AgentTask.owner_id == owner_id, AgentTask.id == tid)
                )
                if row is None:
                    raise AnalysisNotFoundError("Agent task was not found.")
                row.cancel_requested = True
                if row.status in {"queued", "running"}:
                    row.status = "cancelled"
                    row.completed_at = datetime.now(timezone.utc)
                row.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _task_payload(row)

    def append_task_event(
        self,
        *,
        owner_id: str,
        task_id: str,
        seq: int,
        event_type: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        tid = _uuid(task_id)
        with self._session_factory() as session:
            with session.begin():
                row = AgentTaskEvent(
                    task_id=tid,
                    owner_id=owner_id,
                    seq=int(seq),
                    event_type=event_type,
                    payload=dict(payload or {}),
                )
                session.add(row)
                session.flush()
                return {
                    "id": str(row.id),
                    "task_id": str(row.task_id),
                    "seq": row.seq,
                    "event_type": row.event_type,
                    "payload": dict(row.payload or {}),
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }

    def list_task_events(self, owner_id: str, task_id: str, *, after_seq: int = 0) -> list[dict[str, Any]]:
        tid = _maybe_uuid(task_id)
        if tid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(AgentTaskEvent)
                .where(
                    AgentTaskEvent.owner_id == owner_id,
                    AgentTaskEvent.task_id == tid,
                    AgentTaskEvent.seq > after_seq,
                )
                .order_by(AgentTaskEvent.seq)
            ).all()
            return [
                {
                    "id": str(r.id),
                    "task_id": str(r.task_id),
                    "seq": r.seq,
                    "event_type": r.event_type,
                    "payload": dict(r.payload or {}),
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ]

    def log_provider_usage(
        self,
        *,
        owner_id: str,
        provider: str,
        model: str,
        role: str = "",
        task_id: str | None = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        latency_ms: float | None = None,
        status: str = "succeeded",
        error_category: str | None = None,
    ) -> None:
        with self._session_factory() as session:
            with session.begin():
                session.add(
                    AgentProviderUsage(
                        task_id=_maybe_uuid(task_id),
                        owner_id=owner_id,
                        role=role[:64],
                        provider=provider[:40],
                        model=model[:120],
                        prompt_tokens=max(0, int(prompt_tokens)),
                        completion_tokens=max(0, int(completion_tokens)),
                        total_tokens=max(0, int(total_tokens)),
                        latency_ms=latency_ms,
                        status=status[:32],
                        error_category=error_category[:64] if error_category else None,
                    )
                )

    # ---- Paper Analysis Batches ----
    def create_batch(
        self,
        *,
        owner_id: str,
        items: list[dict[str, Any]],
        project_id: str | None = None,
        task_id: str | None = None,
        max_concurrency: int = 2,
        configuration: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                batch = PaperAnalysisBatch(
                    owner_id=owner_id,
                    project_id=_maybe_uuid(project_id),
                    task_id=_maybe_uuid(task_id),
                    status="queued",
                    total_papers=len(items),
                    max_concurrency=max(1, int(max_concurrency)),
                    configuration=dict(configuration or {}),
                )
                session.add(batch)
                session.flush()
                item_rows: list[PaperAnalysisBatchItem] = []
                for entry in items:
                    it = PaperAnalysisBatchItem(
                        batch_id=batch.id,
                        owner_id=owner_id,
                        project_paper_id=_maybe_uuid(entry.get("project_paper_id")),
                        filename=str(entry.get("filename") or "paper.pdf")[:500],
                        file_path=str(entry.get("file_path") or ""),
                        file_hash=str(entry.get("file_hash") or ""),
                        status=str(entry.get("status") or "uploaded"),
                        prompt_version=str(entry.get("prompt_version") or "paper-analysis-v1"),
                    )
                    session.add(it)
                    item_rows.append(it)
                session.flush()
                return _batch_payload(batch, item_rows)

    def get_batch(self, owner_id: str, batch_id: str, *, include_paths: bool = False) -> dict[str, Any] | None:
        bid = _maybe_uuid(batch_id)
        if bid is None:
            return None
        with self._session_factory() as session:
            batch = session.scalar(
                select(PaperAnalysisBatch).where(
                    PaperAnalysisBatch.owner_id == owner_id,
                    PaperAnalysisBatch.id == bid,
                )
            )
            if batch is None:
                return None
            items = session.scalars(
                select(PaperAnalysisBatchItem)
                .where(PaperAnalysisBatchItem.batch_id == batch.id)
                .order_by(PaperAnalysisBatchItem.created_at)
            ).all()
            return _batch_payload(batch, items, include_paths=include_paths)

    def update_batch_item(
        self,
        owner_id: str,
        batch_id: str,
        item_id: str,
        *,
        status: str,
        cached_hit: bool | None = None,
        analysis_report_id: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        retry_count: int | None = None,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> dict[str, Any]:
        bid = _uuid(batch_id)
        iid = _uuid(item_id)
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(PaperAnalysisBatchItem).where(
                        PaperAnalysisBatchItem.id == iid,
                        PaperAnalysisBatchItem.batch_id == bid,
                        PaperAnalysisBatchItem.owner_id == owner_id,
                    )
                )
                if row is None:
                    raise AnalysisNotFoundError("Batch item was not found.")
                row.status = status
                if cached_hit is not None:
                    row.cached_hit = cached_hit
                if analysis_report_id is not None:
                    row.analysis_report_id = _maybe_uuid(analysis_report_id)
                if provider is not None:
                    row.provider = provider
                if model is not None:
                    row.model = model
                if retry_count is not None:
                    row.retry_count = int(retry_count)
                if error_category is not None:
                    row.error_category = error_category
                if error_message is not None:
                    row.error_message = error_message[:2000]
                row.updated_at = now
                session.flush()
                return _batch_item_payload(row)

    def refresh_batch_counters(
        self,
        owner_id: str,
        batch_id: str,
        *,
        status_override: str | None = None,
        gap_analysis_id: str | None = None,
        error_summary: str | None = None,
    ) -> dict[str, Any]:
        bid = _uuid(batch_id)
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            with session.begin():
                batch = session.scalar(
                    select(PaperAnalysisBatch).where(
                        PaperAnalysisBatch.id == bid,
                        PaperAnalysisBatch.owner_id == owner_id,
                    )
                )
                if batch is None:
                    raise AnalysisNotFoundError("Paper analysis batch was not found.")
                items = session.scalars(
                    select(PaperAnalysisBatchItem).where(PaperAnalysisBatchItem.batch_id == bid)
                ).all()
                batch.cached_count = sum(1 for i in items if i.status == "cached" or i.cached_hit)
                batch.completed_count = sum(1 for i in items if i.status in {"completed", "cached"})
                batch.failed_count = sum(1 for i in items if i.status in {"failed", "needs_review", "rate_limited"})
                if gap_analysis_id is not None:
                    batch.gap_analysis_id = _maybe_uuid(gap_analysis_id)
                if error_summary is not None:
                    batch.error_summary = error_summary[:2000]
                if status_override is not None:
                    batch.status = status_override
                    if status_override in {"completed", "partial", "failed", "cancelled"}:
                        batch.completed_at = now
                batch.updated_at = now
                session.flush()
                return _batch_payload(batch, items)

    def cancel_batch(self, owner_id: str, batch_id: str) -> dict[str, Any]:
        bid = _maybe_uuid(batch_id)
        if bid is None:
            raise AnalysisNotFoundError("Invalid batch ID.")
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            with session.begin():
                batch = session.scalar(
                    select(PaperAnalysisBatch).where(
                        PaperAnalysisBatch.id == bid,
                        PaperAnalysisBatch.owner_id == owner_id,
                    )
                )
                if batch is None:
                    raise AnalysisNotFoundError("Batch was not found.")
                batch.cancel_requested = True
                if batch.status in {"queued", "analyzing", "retrying"}:
                    batch.status = "cancelled"
                    batch.completed_at = now
                items = session.scalars(
                    select(PaperAnalysisBatchItem).where(PaperAnalysisBatchItem.batch_id == bid)
                ).all()
                for it in items:
                    if it.status in {"uploaded", "queued", "cache_check"}:
                        it.status = "cancelled"
                        it.updated_at = now
                session.flush()
                return _batch_payload(batch, items)

    # ---- Immutable Versioned Research Context Packages ----
    def create_context_package(
        self,
        *,
        owner_id: str,
        project_id: str,
        title: str,
        payload: dict[str, Any],
        selected_gap_id: str | None = None,
        refresh_reason: str = "Initial context snapshot",
    ) -> dict[str, Any]:
        proj_uuid = _uuid(project_id)
        clean_payload = copy.deepcopy(payload)
        digest = compute_context_digest(clean_payload)
        with self._session_factory() as session:
            with session.begin():
                pkg = ResearchContextPackage(
                    owner_id=owner_id,
                    project_id=proj_uuid,
                    title=title[:400],
                    current_version_number=1,
                    selected_gap_id=_maybe_uuid(selected_gap_id),
                    latest_digest=digest,
                    status="active",
                )
                session.add(pkg)
                session.flush()
                ver = ResearchContextPackageVersion(
                    package_id=pkg.id,
                    owner_id=owner_id,
                    project_id=proj_uuid,
                    version_number=1,
                    content_checksum=digest,
                    immutable_locked=True,
                    payload=clean_payload,
                    refresh_reason=refresh_reason[:500],
                )
                session.add(ver)
                session.flush()
                pkg.latest_version_id = ver.id
                session.flush()
                return _pkg_payload(pkg, [ver])

    def get_context_package(
        self,
        owner_id: str,
        package_id: str,
        *,
        version_number: int | None = None,
        expected_digest: str | None = None,
    ) -> dict[str, Any]:
        pid = _maybe_uuid(package_id)
        if pid is None:
            raise AnalysisNotFoundError("Invalid context package ID.")
        with self._session_factory() as session:
            pkg = session.scalar(
                select(ResearchContextPackage).where(
                    ResearchContextPackage.id == pid,
                    ResearchContextPackage.owner_id == owner_id,
                )
            )
            if pkg is None:
                raise AnalysisNotFoundError("Research context package was not found for this user.")
            versions = session.scalars(
                select(ResearchContextPackageVersion)
                .where(
                    ResearchContextPackageVersion.package_id == pkg.id,
                    ResearchContextPackageVersion.owner_id == owner_id,
                )
                .order_by(ResearchContextPackageVersion.version_number)
            ).all()
            target = (
                next((v for v in versions if v.version_number == version_number), None)
                if version_number is not None
                else (versions[-1] if versions else None)
            )
            if target is None:
                raise AnalysisNotFoundError(
                    f"Requested context package version v{version_number} does not exist."
                )
            recomputed = compute_context_digest(dict(target.payload or {}))
            if recomputed != target.content_checksum:
                raise ResearchInputValidationError(
                    "Research context snapshot checksum integrity verification failed."
                )
            if expected_digest and expected_digest != target.content_checksum:
                raise ResearchInputValidationError(
                    f"Context snapshot digest mismatch (expected {expected_digest[:12]}..., got {target.content_checksum[:12]}...)."
                )
            res = _pkg_payload(pkg, versions)
            res["active_version"] = _pkg_version_payload(target)
            return res

    def refresh_context_package(
        self,
        owner_id: str,
        package_id: str,
        *,
        payload: dict[str, Any],
        selected_gap_id: str | None = None,
        refresh_reason: str = "Explicit context refresh",
    ) -> dict[str, Any]:
        pid = _uuid(package_id)
        clean_payload = copy.deepcopy(payload)
        digest = compute_context_digest(clean_payload)
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            with session.begin():
                pkg = session.scalar(
                    select(ResearchContextPackage).where(
                        ResearchContextPackage.id == pid,
                        ResearchContextPackage.owner_id == owner_id,
                    )
                )
                if pkg is None:
                    raise AnalysisNotFoundError("Research context package was not found for this user.")
                next_ver = int(pkg.current_version_number or 1) + 1
                ver = ResearchContextPackageVersion(
                    package_id=pkg.id,
                    owner_id=owner_id,
                    project_id=pkg.project_id,
                    version_number=next_ver,
                    content_checksum=digest,
                    immutable_locked=True,
                    payload=clean_payload,
                    refresh_reason=refresh_reason[:500],
                )
                session.add(ver)
                session.flush()
                pkg.current_version_number = next_ver
                pkg.latest_version_id = ver.id
                pkg.latest_digest = digest
                if selected_gap_id:
                    pkg.selected_gap_id = _maybe_uuid(selected_gap_id)
                pkg.updated_at = now
                session.flush()
                all_versions = session.scalars(
                    select(ResearchContextPackageVersion)
                    .where(ResearchContextPackageVersion.package_id == pkg.id)
                    .order_by(ResearchContextPackageVersion.version_number)
                ).all()
                res = _pkg_payload(pkg, all_versions)
                res["active_version"] = _pkg_version_payload(ver)
                return res

    # ---- Scoped Token Usage Aggregation ----
    def summarize_provider_usage(
        self,
        *,
        owner_id: str,
        project_id: str | None = None,
        scope: str | None = None,
    ) -> dict[str, Any]:
        """Aggregate actual provider-reported token usage scoped to owner and project/general workspace.

        Combines `agent_provider_usage` (joined to `agent_tasks`) and deduplicated
        assistant `research_chat_messages` (for turns without a matching `task_id`
        in `agent_provider_usage`, such as DirectChatService turns) so the same
        request is never double-counted and missing metadata stays distinguishable.
        """
        clean_project_id = str(project_id).strip() if project_id else ""
        norm_scope = (scope or "").strip().lower()

        with self._session_factory() as session:
            inspector = inspect(session.bind)
            has_project_table = inspector.has_table(ResearchProject.__tablename__)
            has_usage_table = inspector.has_table(AgentProviderUsage.__tablename__)
            has_task_table = inspector.has_table(AgentTask.__tablename__)
            has_conv_table = inspector.has_table(ResearchConversation.__tablename__)
            has_msg_table = inspector.has_table(ResearchChatMessage.__tablename__)

            resolved_project_uuid: uuid.UUID | None = None
            if clean_project_id:
                if has_project_table:
                    proj_row = _resolve_authorized_project(session, owner_id, clean_project_id)
                    resolved_project_uuid = proj_row.id
                else:
                    resolved_project_uuid = _maybe_uuid(clean_project_id)
                    if resolved_project_uuid is None:
                        raise AnalysisNotFoundError("Project was not found for this user.")
                effective_scope = "project"
            else:
                effective_scope = "general" if norm_scope in {"", "general", "user"} else norm_scope

            buckets: dict[tuple[str, str], dict[str, Any]] = {}
            seen_task_ids: set[str] = set()
            task_message_usage_by_task_id: dict[str, dict[str, Any] | None] = {}
            latest_at: datetime | None = None

            def _ensure_bucket(provider: str, model: str) -> dict[str, Any]:
                key = (provider, model)
                bucket = buckets.get(key)
                if bucket is None:
                    bucket = {
                        "provider": provider,
                        "model": model,
                        "display_name": _model_display_name(provider, model),
                        "provider_label": _provider_label(provider),
                        "known_input_tokens": 0,
                        "known_output_tokens": 0,
                        "known_total_tokens": 0,
                        "requests": 0,
                        "succeeded_requests": 0,
                        "failed_requests": 0,
                        "reported_usage_requests": 0,
                        "missing_usage_requests": 0,
                    }
                    buckets[key] = bucket
                return bucket

            def _track_timestamp(ts: datetime | None) -> None:
                nonlocal latest_at
                if ts is None:
                    return
                ts_norm = ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)
                if latest_at is None or ts_norm > latest_at:
                    latest_at = ts_norm

            # Pre-inspect chat messages in scope so we know both:
            # 1) explicit token_usage dicts on task-linked turns (if 0 was explicitly reported vs missing),
            # 2) non-task turns (e.g. DirectChatService) not present in agent_provider_usage.
            scoped_messages: list[tuple[ResearchChatMessage, uuid.UUID | None]] = []
            if has_conv_table and has_msg_table:
                msg_stmt = (
                    select(ResearchChatMessage, ResearchConversation.project_id)
                    .join(ResearchConversation, ResearchChatMessage.conversation_id == ResearchConversation.id)
                    .where(
                        ResearchConversation.owner_id == owner_id,
                        ResearchChatMessage.role == "assistant",
                    )
                )
                if resolved_project_uuid is not None:
                    msg_stmt = msg_stmt.where(ResearchConversation.project_id == resolved_project_uuid)
                else:
                    msg_stmt = msg_stmt.where(ResearchConversation.project_id.is_(None))
                for msg_row, conv_proj_id in session.execute(msg_stmt).all():
                    scoped_messages.append((msg_row, conv_proj_id))
                    meta = dict(msg_row.metadata_json or {})
                    tid = str(meta.get("task_id") or "").strip()
                    if tid:
                        tu = meta.get("token_usage")
                        task_message_usage_by_task_id[tid] = tu if isinstance(tu, dict) else None

            if has_usage_table and has_task_table:
                usage_stmt = (
                    select(AgentProviderUsage, AgentTask.project_id)
                    .outerjoin(AgentTask, AgentProviderUsage.task_id == AgentTask.id)
                    .where(AgentProviderUsage.owner_id == owner_id)
                )
                if resolved_project_uuid is not None:
                    usage_stmt = usage_stmt.where(AgentTask.project_id == resolved_project_uuid)
                else:
                    usage_stmt = usage_stmt.where(
                        or_(AgentProviderUsage.task_id.is_(None), AgentTask.project_id.is_(None))
                    )
                for usage_row, _task_proj_id in session.execute(usage_stmt).all():
                    prov = (usage_row.provider or "").strip().lower()
                    mdl = (usage_row.model or "").strip()
                    if not prov or not mdl or prov == "deterministic" or mdl == "instant":
                        continue
                    bucket = _ensure_bucket(prov, mdl)
                    bucket["requests"] += 1
                    is_failed = (usage_row.status or "").strip().lower() != "succeeded" or bool(usage_row.error_category)
                    if is_failed:
                        bucket["failed_requests"] += 1
                    else:
                        bucket["succeeded_requests"] += 1

                    in_tok = max(0, int(usage_row.prompt_tokens or 0))
                    out_tok = max(0, int(usage_row.completion_tokens or 0))
                    tot_tok = max(0, int(usage_row.total_tokens or (in_tok + out_tok)))

                    if in_tok > 0 or out_tok > 0 or tot_tok > 0:
                        bucket["reported_usage_requests"] += 1
                        bucket["known_input_tokens"] += in_tok
                        bucket["known_output_tokens"] += out_tok
                        bucket["known_total_tokens"] += tot_tok
                    elif not is_failed:
                        # Check if a linked message explicitly reported zero tokens vs omitted token_usage.
                        tid_str = str(usage_row.task_id) if usage_row.task_id else ""
                        msg_tu = task_message_usage_by_task_id.get(tid_str) if tid_str else None
                        if isinstance(msg_tu, dict) and any(
                            msg_tu.get(k) is not None
                            for k in ("input_tokens", "output_tokens", "total_tokens", "prompt_tokens", "completion_tokens")
                        ):
                            bucket["reported_usage_requests"] += 1
                        else:
                            bucket["missing_usage_requests"] += 1

                    if usage_row.task_id is not None:
                        seen_task_ids.add(str(usage_row.task_id))
                    _track_timestamp(usage_row.created_at)

            for msg_row, _conv_proj_id in scoped_messages:
                meta = dict(msg_row.metadata_json or {})
                tid = str(meta.get("task_id") or "").strip()
                if tid and tid in seen_task_ids:
                    # Already recorded in agent_provider_usage; skip to prevent duplicate counting.
                    continue
                prov = str(meta.get("selected_provider") or "").strip().lower()
                mdl = str(meta.get("selected_model") or "").strip()
                if not prov or not mdl or prov == "deterministic" or mdl == "instant":
                    continue

                bucket = _ensure_bucket(prov, mdl)
                bucket["requests"] += 1
                exec_status = str(meta.get("execution_status") or msg_row.status or "").strip().lower()
                is_failed = exec_status == "failed" or bool(meta.get("error_category"))
                if is_failed:
                    bucket["failed_requests"] += 1
                else:
                    bucket["succeeded_requests"] += 1

                tu = meta.get("token_usage")
                has_explicit_tu = isinstance(tu, dict) and any(
                    tu.get(k) is not None
                    for k in ("input_tokens", "output_tokens", "total_tokens", "prompt_tokens", "completion_tokens")
                )
                if has_explicit_tu:
                    in_tok = max(0, int(tu.get("input_tokens") if tu.get("input_tokens") is not None else (tu.get("prompt_tokens") or 0)))
                    out_tok = max(0, int(tu.get("output_tokens") if tu.get("output_tokens") is not None else (tu.get("completion_tokens") or 0)))
                    tot_tok = max(0, int(tu.get("total_tokens") if tu.get("total_tokens") is not None else (in_tok + out_tok)))
                    bucket["reported_usage_requests"] += 1
                    bucket["known_input_tokens"] += in_tok
                    bucket["known_output_tokens"] += out_tok
                    bucket["known_total_tokens"] += tot_tok
                elif not is_failed:
                    bucket["missing_usage_requests"] += 1

                _track_timestamp(msg_row.created_at)

            models_out: list[dict[str, Any]] = []
            for b in buckets.values():
                has_reported = b["reported_usage_requests"] > 0
                has_missing = b["missing_usage_requests"] > 0
                only_failed = b["failed_requests"] > 0 and b["succeeded_requests"] == 0 and not has_reported
                usage_available = has_reported or only_failed
                models_out.append(
                    {
                        "provider": b["provider"],
                        "model": b["model"],
                        "display_name": b["display_name"],
                        "provider_label": b["provider_label"],
                        "input_tokens": b["known_input_tokens"] if usage_available else None,
                        "output_tokens": b["known_output_tokens"] if usage_available else None,
                        "total_tokens": b["known_total_tokens"] if usage_available else None,
                        "requests": b["requests"],
                        "succeeded_requests": b["succeeded_requests"],
                        "failed_requests": b["failed_requests"],
                        "usage_available": usage_available,
                        "usage_partial": has_reported and has_missing,
                        "missing_usage_requests": b["missing_usage_requests"],
                    }
                )

            models_out.sort(
                key=lambda item: (
                    -(item["total_tokens"] if item["total_tokens"] is not None else -1),
                    -item["requests"],
                    item["provider"],
                    item["model"],
                )
            )

            total_requests = sum(m["requests"] for m in models_out)
            total_succeeded = sum(m["succeeded_requests"] for m in models_out)
            total_failed = sum(m["failed_requests"] for m in models_out)

            if not models_out:
                agg_input: int | None = 0
                agg_output: int | None = 0
                agg_total: int | None = 0
                usage_complete = True
            else:
                available_models = [m for m in models_out if m["usage_available"]]
                if not available_models:
                    agg_input = None
                    agg_output = None
                    agg_total = None
                    usage_complete = False
                else:
                    agg_input = sum(int(m["input_tokens"] or 0) for m in available_models)
                    agg_output = sum(int(m["output_tokens"] or 0) for m in available_models)
                    agg_total = sum(int(m["total_tokens"] or 0) for m in available_models)
                    usage_complete = all(m["usage_available"] and not m["usage_partial"] for m in models_out)

            return {
                "scope": effective_scope,
                "project_id": str(resolved_project_uuid) if resolved_project_uuid else None,
                "input_tokens": agg_input,
                "output_tokens": agg_output,
                "total_tokens": agg_total,
                "requests": total_requests,
                "succeeded_requests": total_succeeded,
                "failed_requests": total_failed,
                "models": models_out,
                "usage_complete": usage_complete,
                "updated_at": latest_at.isoformat() if latest_at else None,
            }
