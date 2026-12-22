"""Bridge connecting existing Research Conversation Chat to Master Supervisor & RoleBasedModelRouter."""

from __future__ import annotations

import inspect
import logging
import time
from typing import Any, Iterator

from research_core.agents.orchestration.budgets import BudgetLimits
from research_core.agents.orchestration.routing import MasterRoutePlan, route_master_intent
from research_core.config import PlatformSettings
from research_core.exceptions import ProviderConfigurationError
from research_core.providers.llm.errors import ClassifiedProviderError
from research_core.providers.llm.model_router import ModelSelection, RoleBasedModelRouter
from research_core.providers.llm.registry import get_provider_registry

from .telemetry import ChatPerformanceTracker

logger = logging.getLogger(__name__)

_NON_FALLBACK_CATEGORIES = {"authentication_failed", "invalid_request"}


def _specialist_to_role(plan: MasterRoutePlan) -> tuple[str | None, str]:
    """Map MasterRoutePlan intent & supervisor to the primary specialist and configured routing role."""
    if plan.intent == "research_gap_analysis":
        return "gap_researcher", "gap_researcher"
    if plan.intent == "cross_paper_analysis":
        return "cross_paper_analyst", "cross_paper_analyst"
    if plan.intent == "paper_analysis":
        return "paper_analyst", "paper_analyst"
    if plan.intent == "research_assisted_chat":
        return "web_researcher", "research_supervisor"

    primary_specialist = plan.agents[0] if plan.agents else None
    if plan.supervisor in {"development_supervisor", "hybrid"} or primary_specialist in {
        "development_planner",
        "methodology_agent",
        "architecture_agent",
        "coding_agent",
        "experiment_agent",
    }:
        return primary_specialist, "development_supervisor"
    if primary_specialist == "independent_reviewer":
        return primary_specialist, "independent_reviewer"
    return primary_specialist, "research_supervisor"


def _load_authorized_development_context(
    *,
    owner_id: str,
    project: dict[str, Any] | None,
    scope: str,
    active_gap: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Load read-only workspace stage and context-package provenance without mutating approvals."""
    if scope == "general" or project is None:
        return None
    project_id = str(project.get("id") or "").strip()
    if not project_id:
        return None

    dev_ctx: dict[str, Any] = {}
    gap_id = str((active_gap or {}).get("id") or "").strip()

    try:
        from adapters.persistence.postgres_gap_development import PostgresGapDevelopmentRepository

        dev_repo = PostgresGapDevelopmentRepository()
        ws = dev_repo.get_workspace_by_gap(owner_id, gap_id) if gap_id else None
        if ws is None and hasattr(dev_repo, "list_workspaces_for_project"):
            items = dev_repo.list_workspaces_for_project(owner_id, project_id)
            ws = items[0] if items else None
        if isinstance(ws, dict) and ws.get("id"):
            dev_ctx["development_workspace_id"] = str(ws["id"])
            dev_ctx["current_stage"] = ws.get("current_stage")
            dev_ctx["stage_statuses"] = dict(ws.get("stage_statuses") or {})
            dev_ctx["approved_snapshot_id"] = str(ws["approved_snapshot_id"]) if ws.get("approved_snapshot_id") else None
    except Exception:  # noqa: BLE001
        pass

    try:
        from sqlalchemy import select
        from database.models.multi_agent import ResearchContextPackage
        from database.session import SessionLocal

        with SessionLocal() as session:
            pkg = session.scalar(
                select(ResearchContextPackage)
                .where(
                    ResearchContextPackage.owner_id == owner_id,
                    ResearchContextPackage.project_id == project_id,
                )
                .order_by(ResearchContextPackage.updated_at.desc())
                .limit(1)
            )
            if pkg is not None:
                dev_ctx["context_package_id"] = str(pkg.id)
                dev_ctx["context_package_version"] = int(pkg.current_version_number or 1)
                dev_ctx["context_snapshot_digest"] = pkg.latest_digest
    except Exception:  # noqa: BLE001
        pass

    return dev_ctx or None


class ResearchChatOrchestrator:
    """Routes Research/Development conversation turns through Master Supervisor & RoleBasedModelRouter."""

    def __init__(
        self,
        *,
        orch_repo: Any | None = None,
        router: RoleBasedModelRouter | None = None,
    ) -> None:
        self._orch_repo = orch_repo
        self._router = router

    def _get_orch_repo(self):
        if self._orch_repo is not None:
            return self._orch_repo
        try:
            from adapters.persistence.postgres_orchestration import PostgresOrchestrationRepository

            return PostgresOrchestrationRepository()
        except Exception:  # noqa: BLE001
            return None

    def _get_router(self) -> RoleBasedModelRouter:
        if self._router is not None:
            return self._router
        return RoleBasedModelRouter(get_provider_registry())

    def classify_turn(
        self,
        *,
        message: str,
        ui_action: str | None,
        scope: str,
        owner_id: str,
        project: dict[str, Any] | None,
        loaded_papers: list[dict[str, Any]] | None,
        active_gap: dict[str, Any] | None,
        enable_db_telemetry: bool = True,
    ) -> tuple[MasterRoutePlan, str | None, str, dict[str, Any] | None]:
        dev_ctx = (
            _load_authorized_development_context(
                owner_id=owner_id,
                project=project,
                scope=scope,
                active_gap=active_gap,
            )
            if enable_db_telemetry
            else None
        )
        plan = route_master_intent(
            requested_intent=ui_action,
            query=message,
            has_papers=bool(loaded_papers),
            has_context_package=bool(dev_ctx and dev_ctx.get("context_package_id")),
        )
        specialist, role = _specialist_to_role(plan)
        return plan, specialist, role, dev_ctx

    def _record_task_start(
        self,
        *,
        owner_id: str,
        correlation_id: str,
        conversation_id: str,
        project: dict[str, Any] | None,
        plan: MasterRoutePlan,
        role: str,
        message: str,
        dev_ctx: dict[str, Any] | None,
    ) -> str | None:
        repo = self._get_orch_repo()
        if repo is None:
            return None
        try:
            limits = BudgetLimits.from_settings()
            task = repo.create_task(
                owner_id=owner_id,
                correlation_id=correlation_id,
                intent=plan.intent,
                domain="research_chat",
                project_id=str(project["id"]) if project and project.get("id") else None,
                input_payload={
                    "conversation_id": conversation_id,
                    "query": message[:1000],
                    "role": role,
                    "reason": plan.reason,
                },
                context_package_id=(dev_ctx or {}).get("context_package_id"),
                context_snapshot_digest=(dev_ctx or {}).get("context_snapshot_digest"),
                token_budget={"max_tokens": limits.max_tokens},
                execution_budget=limits.to_dict(),
            )
            task_id = str(task["id"])
            repo.update_task(
                owner_id,
                task_id,
                status="running",
                selected_supervisor=plan.supervisor,
                selected_agents=list(plan.agents),
                execution_plan=list(plan.execution_plan),
            )
            repo.append_task_event(
                owner_id=owner_id,
                task_id=task_id,
                seq=1,
                event_type="supervisor_selected",
                payload={
                    "supervisor": plan.supervisor,
                    "intent": plan.intent,
                    "role": role,
                    "agents": list(plan.agents),
                    "reason": plan.reason,
                    "conversation_id": conversation_id,
                },
            )
            return task_id
        except Exception:  # noqa: BLE001 - chat never fails if mock DB lacks orchestration tables
            return None

    def _record_task_finish(
        self,
        *,
        owner_id: str,
        task_id: str | None,
        status: str,
        supervisor: str,
        specialist: str | None,
        role: str,
        provider_name: str,
        model_name: str,
        latency_ms: float,
        token_usage: dict[str, Any] | None,
        fallback_attempts: int,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> None:
        if not task_id:
            return
        repo = self._get_orch_repo()
        if repo is None:
            return
        try:
            usage = dict(token_usage or {})
            in_tok = int(usage.get("input_tokens") or 0)
            out_tok = int(usage.get("output_tokens") or 0)
            tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
            if provider_name and model_name:
                repo.log_provider_usage(
                    owner_id=owner_id,
                    task_id=task_id,
                    role=role,
                    provider=provider_name,
                    model=model_name,
                    prompt_tokens=in_tok,
                    completion_tokens=out_tok,
                    total_tokens=tot_tok,
                    latency_ms=latency_ms,
                    status="failed" if (status == "failed" or error_category) else "succeeded",
                    error_category=error_category,
                )
            repo.append_task_event(
                owner_id=owner_id,
                task_id=task_id,
                seq=2,
                event_type="task_completed" if status in {"completed", "partial"} else "task_failed",
                payload={
                    "status": status,
                    "selected_supervisor": supervisor,
                    "selected_specialist": specialist,
                    "selected_provider": provider_name,
                    "selected_model": model_name,
                    "fallback_attempts": fallback_attempts,
                    "latency_ms": latency_ms,
                },
            )
            repo.update_task(
                owner_id,
                task_id,
                status="completed" if status in {"completed", "search_failed"} else status,
                completed_steps=[s for s in (supervisor, specialist) if s],
                provider_usage=[
                    {
                        "role": role,
                        "provider": provider_name,
                        "model": model_name,
                        "latency_ms": latency_ms,
                        "fallback_attempts": fallback_attempts,
                        **(usage or {}),
                    }
                ],
                error_category=error_category,
                error_message=error_message,
            )
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _supports_kwarg(fn: Any, kw: str) -> bool:
        try:
            sig = inspect.signature(fn)
            if kw in sig.parameters:
                return True
            return any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        except (TypeError, ValueError):
            return False

    def stream_chat_turn(
        self,
        *,
        owner_id: str,
        conversation_id: str,
        correlation_id: str,
        message: str,
        scope: str,
        conversation: dict[str, Any],
        project: dict[str, Any] | None,
        history: list[dict[str, str]],
        loaded_papers: list[dict[str, Any]] | None,
        active_gap: dict[str, Any] | None,
        web_search_enabled: bool,
        ui_action: str | None,
        checkpointer: Any | None,
        cancel_event: Any | None,
        agent_service_mod: Any,
        tracker: ChatPerformanceTracker | None = None,
        enable_db_telemetry: bool = True,
    ) -> Iterator[dict[str, Any]]:
        """Execute research/development chat turn through Master Supervisor & RoleBasedModelRouter."""
        plan, specialist, role, dev_ctx = self.classify_turn(
            message=message,
            ui_action=ui_action,
            scope=scope,
            owner_id=owner_id,
            project=project,
            loaded_papers=loaded_papers,
            active_gap=active_gap,
            enable_db_telemetry=enable_db_telemetry,
        )

        # Estimate token footprint safely from history + papers + prompt
        est_tokens = max(512, (len(message) + sum(len(str(h.get("content") or "")) for h in history)) // 4)
        router = self._get_router()
        requires_tools = bool(
            (scope != "general")
            or (web_search_enabled)
        )
        selections = router.candidate_selections(
            role=role,
            task_complexity="standard",
            requires_structured_output=True,
            requires_tool_calling=requires_tools,
            requires_streaming=True,
            estimated_input_tokens=est_tokens,
            output_reserve_tokens=4096,
        )

        task_id = (
            self._record_task_start(
                owner_id=owner_id,
                correlation_id=correlation_id,
                conversation_id=conversation_id,
                project=project,
                plan=plan,
                role=role,
                message=message,
                dev_ctx=dev_ctx,
            )
            if enable_db_telemetry
            else None
        )

        fallback_attempts = 0
        used_provider_name = selections[0].provider_name
        used_model_name = selections[0].model
        routing_reason = f"{plan.reason}; {selections[0].selection_reason}"
        last_exc: Exception | None = None
        final_status = "completed"
        collected_sources: list[dict[str, Any]] = []
        emitted_delta = False
        attempt_t0 = time.perf_counter()
        active_provider: Any = selections[0].provider

        for idx, sel in enumerate(selections):
            if cancel_event is not None and cancel_event.is_set():
                final_status = "cancelled"
                break

            active_provider = sel.provider
            used_provider_name = sel.provider_name
            used_model_name = sel.model
            routing_reason = f"{plan.reason}; {sel.selection_reason}"
            attempt_t0 = time.perf_counter()

            yield {
                "event": "agent_status",
                "data": {
                    "status": f"Routing via {plan.supervisor}" + (f" ({specialist})" if specialist else ""),
                    "route": "research",
                    "task_id": task_id,
                    "selected_supervisor": plan.supervisor,
                    "selected_specialist": specialist,
                    "selected_provider": used_provider_name,
                    "selected_model": used_model_name,
                    "routing_reason": routing_reason,
                    "fallback_attempts": fallback_attempts,
                },
            }

            try:
                if scope == "general":
                    gen_kwargs: dict[str, Any] = {
                        "web_search_enabled": web_search_enabled,
                        "checkpointer": checkpointer,
                        "cancel_event": cancel_event,
                    }
                    if self._supports_kwarg(agent_service_mod.build_general_agent, "provider"):
                        gen_kwargs["provider"] = sel.provider
                    if self._supports_kwarg(agent_service_mod.build_general_agent, "role"):
                        gen_kwargs["role"] = role
                    runtime = agent_service_mod.build_general_agent(**gen_kwargs)
                    context: dict[str, Any] = {}
                else:
                    proj_kwargs: dict[str, Any] = {
                        "owner_id": owner_id,
                        "project": project,
                        "scope": scope,
                        "selected_paper_ids": conversation.get("selected_paper_ids", []),
                        "web_search_enabled": web_search_enabled,
                        "checkpointer": checkpointer,
                        "cancel_event": cancel_event,
                        "active_gap": active_gap,
                    }
                    if self._supports_kwarg(agent_service_mod.build_project_agent, "intent_message"):
                        proj_kwargs["intent_message"] = message
                    if self._supports_kwarg(agent_service_mod.build_project_agent, "provider"):
                        proj_kwargs["provider"] = sel.provider
                    if self._supports_kwarg(agent_service_mod.build_project_agent, "role"):
                        proj_kwargs["role"] = role
                    runtime, _chat_repo, context = agent_service_mod.build_project_agent(**proj_kwargs)
                    if isinstance(context, dict):
                        context["conversation_id"] = conversation_id
                        context["orchestration"] = {
                            "supervisor": plan.supervisor,
                            "intent": plan.intent,
                            "specialist": specialist,
                            "planned_agents": list(plan.agents),
                        }
                        if dev_ctx is not None:
                            context["development_context"] = dev_ctx

                if tracker is not None:
                    tracker.llm_call_count += 1

                buffered_complete: dict[str, Any] | None = None
                for ev in runtime.stream(
                    message,
                    context=context,
                    history=history,
                    thread_id=conversation_id,
                    cancel_event=cancel_event,
                ):
                    ev_name = ev.get("event")
                    ev_data = dict(ev.get("data") or {})
                    if ev_name == "message_delta" and ev_data.get("content"):
                        emitted_delta = True
                    if ev_data.get("sources"):
                        collected_sources = list(ev_data["sources"])
                    if ev_name == "message_complete":
                        final_status = str(ev_data.get("status") or "completed")
                        buffered_complete = ev_data
                        continue
                    yield {"event": ev_name, "data": ev_data}

                latency_ms = round((time.perf_counter() - attempt_t0) * 1000.0, 2)
                call_metrics = getattr(active_provider, "last_call_metrics", None)
                token_usage = None
                if isinstance(call_metrics, dict) and (
                    call_metrics.get("input_tokens") or call_metrics.get("output_tokens") or call_metrics.get("total_tokens")
                ):
                    token_usage = {
                        "input_tokens": int(call_metrics.get("input_tokens") or 0),
                        "output_tokens": int(call_metrics.get("output_tokens") or 0),
                        "total_tokens": int(call_metrics.get("total_tokens") or 0),
                    }
                    if tracker is not None:
                        tracker.input_tokens = max(tracker.input_tokens, token_usage["input_tokens"])
                        tracker.output_tokens = max(tracker.output_tokens, token_usage["output_tokens"])

                self._record_task_finish(
                    owner_id=owner_id,
                    task_id=task_id,
                    status=final_status,
                    supervisor=plan.supervisor,
                    specialist=specialist,
                    role=role,
                    provider_name=used_provider_name,
                    model_name=used_model_name,
                    latency_ms=latency_ms,
                    token_usage=token_usage,
                    fallback_attempts=fallback_attempts,
                )

                complete_data = dict(buffered_complete or {})
                complete_data.update(
                    {
                        "status": final_status,
                        "route": "research",
                        "task_id": task_id,
                        "correlation_id": correlation_id,
                        "selected_supervisor": plan.supervisor,
                        "selected_specialist": specialist,
                        "selected_provider": used_provider_name,
                        "selected_model": used_model_name,
                        "routing_reason": routing_reason,
                        "fallback_attempts": fallback_attempts,
                        "provider_latency_ms": latency_ms,
                        "token_usage": token_usage,
                    }
                )
                if collected_sources and not complete_data.get("sources"):
                    complete_data["sources"] = collected_sources
                yield {"event": "message_complete", "data": complete_data}
                return

            except ClassifiedProviderError as exc:
                last_exc = exc
                if emitted_delta or exc.category in _NON_FALLBACK_CATEGORIES or idx + 1 >= len(selections):
                    self._record_task_finish(
                        owner_id=owner_id,
                        task_id=task_id,
                        status="failed",
                        supervisor=plan.supervisor,
                        specialist=specialist,
                        role=role,
                        provider_name=used_provider_name,
                        model_name=used_model_name,
                        latency_ms=round((time.perf_counter() - attempt_t0) * 1000.0, 2),
                        token_usage=None,
                        fallback_attempts=fallback_attempts,
                        error_category=exc.category,
                        error_message=str(exc)[:500],
                    )
                    raise
                fallback_attempts += 1
                logger.warning(
                    "Orchestrated chat fallback supervisor=%s role=%s failed=%s:%s category=%s",
                    plan.supervisor,
                    role,
                    used_provider_name,
                    used_model_name,
                    exc.category,
                )
                continue
            except Exception as exc:
                last_exc = exc
                diag = getattr(exc, "diagnostics", None)
                is_retryable = isinstance(diag, dict) and bool(diag.get("retryable"))
                if emitted_delta or not is_retryable or idx + 1 >= len(selections):
                    self._record_task_finish(
                        owner_id=owner_id,
                        task_id=task_id,
                        status="failed",
                        supervisor=plan.supervisor,
                        specialist=specialist,
                        role=role,
                        provider_name=used_provider_name,
                        model_name=used_model_name,
                        latency_ms=round((time.perf_counter() - attempt_t0) * 1000.0, 2),
                        token_usage=None,
                        fallback_attempts=fallback_attempts,
                        error_category=(diag or {}).get("provider_error_classification") or type(exc).__name__,
                        error_message=str(exc)[:500],
                    )
                    raise
                fallback_attempts += 1
                continue

        if last_exc is not None:
            raise last_exc
