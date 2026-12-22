"""PostgreSQL repository for AgentTask, AgentTaskEvent, PaperAnalysisBatch, and ResearchContextPackage."""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select

from database.models.multi_agent import (
    AgentProviderUsage,
    AgentTask,
    AgentTaskEvent,
    PaperAnalysisBatch,
    PaperAnalysisBatchItem,
    ResearchContextPackage,
    ResearchContextPackageVersion,
)
from database.session import SessionLocal
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError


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
