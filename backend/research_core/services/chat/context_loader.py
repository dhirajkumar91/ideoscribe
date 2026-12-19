"""Lazy, route-conditional context loading with versioned TTL summary caching."""

from __future__ import annotations

import threading
import time
from typing import Any

from .intent_router import ChatRoute


class ProjectContextCache:
    """Thread-safe, version-aware, owner/project-isolated TTL cache."""

    def __init__(self, *, ttl_seconds: float = 30.0, max_entries: int = 256) -> None:
        self._ttl_seconds = max(1.0, float(ttl_seconds))
        self._max_entries = max(16, int(max_entries))
        self._lock = threading.Lock()
        self._project_versions: dict[str, int] = {}
        self._entries: dict[tuple[Any, ...], tuple[float, Any]] = {}
        self._gap_entries: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}

    def project_version(self, project_id: str) -> int:
        with self._lock:
            return self._project_versions.get(str(project_id), 0)

    def _evict_if_full(self, store: dict[tuple[Any, ...], tuple[float, Any]]) -> None:
        now = time.monotonic()
        expired = [k for k, (exp, _v) in store.items() if now >= exp]
        for k in expired:
            store.pop(k, None)
        while len(store) >= self._max_entries:
            oldest = min(store.items(), key=lambda item: item[1][0])[0]
            store.pop(oldest, None)

    def get(
        self,
        owner_id: str,
        project_id: str,
        scope: str,
        selected_paper_ids: list[str] | tuple[str, ...],
    ) -> list[dict[str, Any]] | None:
        pid = str(project_id)
        now = time.monotonic()
        with self._lock:
            version = self._project_versions.get(pid, 0)
            key = ("papers", str(owner_id), pid, version, scope, tuple(sorted(selected_paper_ids)))
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires_at, payload = entry
            if now >= expires_at:
                self._entries.pop(key, None)
                return None
            return [dict(item) for item in payload]

    def set(
        self,
        owner_id: str,
        project_id: str,
        scope: str,
        selected_paper_ids: list[str] | tuple[str, ...],
        papers: list[dict[str, Any]],
    ) -> None:
        pid = str(project_id)
        expires_at = time.monotonic() + self._ttl_seconds
        with self._lock:
            version = self._project_versions.get(pid, 0)
            key = ("papers", str(owner_id), pid, version, scope, tuple(sorted(selected_paper_ids)))
            self._evict_if_full(self._entries)
            self._entries[key] = (expires_at, [dict(item) for item in papers])

    def get_active_gap(
        self,
        owner_id: str,
        project_id: str,
        conversation_id: str,
        gap_id: str,
        gap_version_id: str | None = None,
    ) -> dict[str, Any] | None:
        pid = str(project_id)
        now = time.monotonic()
        with self._lock:
            version = self._project_versions.get(pid, 0)
            key = ("gap", str(owner_id), pid, version, str(conversation_id), str(gap_id), str(gap_version_id or ""))
            entry = self._gap_entries.get(key)
            if entry is None:
                return None
            expires_at, payload = entry
            if now >= expires_at:
                self._gap_entries.pop(key, None)
                return None
            return dict(payload)

    def set_active_gap(
        self,
        owner_id: str,
        project_id: str,
        conversation_id: str,
        gap_id: str,
        payload: dict[str, Any],
        gap_version_id: str | None = None,
    ) -> None:
        pid = str(project_id)
        expires_at = time.monotonic() + self._ttl_seconds
        with self._lock:
            version = self._project_versions.get(pid, 0)
            key = ("gap", str(owner_id), pid, version, str(conversation_id), str(gap_id), str(gap_version_id or ""))
            self._evict_if_full(self._gap_entries)
            self._gap_entries[key] = (expires_at, dict(payload))

    def invalidate_project(self, project_id: str) -> None:
        pid = str(project_id)
        with self._lock:
            self._project_versions[pid] = self._project_versions.get(pid, 0) + 1
            for store in (self._entries, self._gap_entries):
                stale = [key for key in store if len(key) > 2 and key[2] == pid]
                for key in stale:
                    store.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._gap_entries.clear()
            self._project_versions.clear()


_DEFAULT_PROJECT_CACHE = ProjectContextCache()


def get_project_context_cache() -> ProjectContextCache:
    return _DEFAULT_PROJECT_CACHE


def invalidate_project_context_cache(project_id: str) -> None:
    _DEFAULT_PROJECT_CACHE.invalidate_project(project_id)


def truncate_history(
    history: list[dict[str, Any]] | None,
    *,
    max_messages: int = 8,
    max_chars: int = 12000,
) -> list[dict[str, str]]:
    """Keep only the most recent conversational turns within the character budget."""
    if not history:
        return []
    candidates = [
        {"role": str(item.get("role") or "user"), "content": str(item.get("content") or "")}
        for item in history[-max_messages:]
        if str(item.get("content") or "").strip()
    ]
    selected: list[dict[str, str]] = []
    remaining = max(500, int(max_chars))
    for item in reversed(candidates):
        text = item["content"]
        if len(text) > remaining:
            if not selected:
                selected.append({"role": item["role"], "content": text[-remaining:]})
            break
        selected.append(item)
        remaining -= len(text)
    selected.reverse()
    return selected


class LazyContextLoader:
    """Loads strictly the context required by each execution route."""

    def __init__(self, *, cache: ProjectContextCache | None = None) -> None:
        self.cache = cache or _DEFAULT_PROJECT_CACHE

    def load_for_route(
        self,
        route: ChatRoute,
        *,
        repo: Any,
        owner_id: str,
        conversation_id: str,
        conversation: dict[str, Any],
        project: dict[str, Any] | None,
        exclude_message_id: str | None = None,
        prefetched_history: list[dict[str, str]] | None = None,
        history_limit: int = 12,
        history_char_budget: int = 12000,
        tracker: Any | None = None,
    ) -> dict[str, Any]:
        if tracker is not None:
            tracker.mark("context_loading_started")

        if route == ChatRoute.INSTANT:
            if tracker is not None:
                tracker.mark("context_loading_completed")
            return {"history": [], "context": {}, "active_gap": None}

        if prefetched_history is not None:
            raw_history = list(prefetched_history)
        else:
            recent = repo.get_recent_messages(owner_id, conversation_id, limit=history_limit) or []
            if tracker is not None:
                tracker.db_query_count += 1
            raw_history = [
                {"role": item["role"], "content": item["content"]}
                for item in recent
                if item.get("id") != exclude_message_id
            ]
        bounded_history = truncate_history(
            raw_history,
            max_messages=history_limit,
            max_chars=history_char_budget,
        )

        scope = conversation.get("scope", "project")
        active_gap = None
        if scope != "general" and project is not None and conversation.get("research_gap_id"):
            if route == ChatRoute.RESEARCH or route == ChatRoute.EXECUTION:
                gap_id = str(conversation["research_gap_id"])
                gap_ver = conversation.get("gap_version_id")
                cached_gap = self.cache.get_active_gap(
                    owner_id, project["id"], conversation_id, gap_id, gap_ver
                )
                if cached_gap is not None:
                    active_gap = cached_gap
                else:
                    try:
                        from adapters.persistence.postgres_gap_investigation import PostgresGapInvestigationRepository

                        active_gap = PostgresGapInvestigationRepository().get_active_gap_context_for_conversation(
                            owner_id, conversation_id
                        )
                        if tracker is not None:
                            tracker.retrieval_count += 1
                            tracker.db_query_count += 1
                        if active_gap is not None:
                            self.cache.set_active_gap(
                                owner_id, project["id"], conversation_id, gap_id, active_gap, gap_ver
                            )
                    except Exception:  # noqa: BLE001
                        active_gap = None

        if route == ChatRoute.DIRECT_LLM:
            compact_context: dict[str, Any] = {}
            if scope != "general" and project is not None:
                compact_context["project_name"] = project.get("name", "")
                compact_context["scope"] = scope
            if active_gap is not None:
                compact_context["active_gap"] = {
                    "id": active_gap.get("id"),
                    "title": active_gap.get("title"),
                    "status": active_gap.get("status"),
                }
            if tracker is not None:
                tracker.mark("context_loading_completed")
            return {"history": bounded_history, "context": compact_context, "active_gap": active_gap}

        if route == ChatRoute.EXECUTION:
            exec_ctx: dict[str, Any] = {}
            if project is not None:
                exec_ctx = {
                    "project_db_id": project.get("id"),
                    "project_external_id": project.get("external_id"),
                    "project_name": project.get("name"),
                    "scope": scope,
                }
            if tracker is not None:
                tracker.mark("context_loading_completed")
            return {"history": bounded_history, "context": exec_ctx, "active_gap": active_gap}

        # ChatRoute.RESEARCH -> project/paper metadata summary from TTL cache when possible.
        papers_summary: list[dict[str, Any]] = []
        if scope != "general" and project is not None:
            selected_ids = list(conversation.get("selected_paper_ids") or [])
            cached_papers = self.cache.get(owner_id, project["id"], scope, selected_ids)
            if cached_papers is not None:
                papers_summary = cached_papers
            elif hasattr(repo, "list_paper_records"):
                records = repo.list_paper_records(project["id"])
                if tracker is not None:
                    tracker.db_query_count += 1
                    tracker.retrieval_count += 1
                allowed = set(selected_ids) if scope == "selected" else {r["id"] for r in records}
                papers_summary = [
                    {
                        "paper_id": p["id"],
                        "filename": p["filename"],
                        "status": p["status"],
                        "analysis_id": p["analysis_id"],
                    }
                    for p in records
                    if p["id"] in allowed
                ]
                self.cache.set(owner_id, project["id"], scope, selected_ids, papers_summary)

        if tracker is not None:
            tracker.mark("context_loading_completed")
        return {
            "history": bounded_history,
            "context": {"cached_papers_summary": papers_summary},
            "active_gap": active_gap,
        }
