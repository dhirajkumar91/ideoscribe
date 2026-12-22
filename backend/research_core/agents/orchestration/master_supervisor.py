"""Top-level Master Supervisor LangGraph coordinating Research and Development subgraphs."""

from __future__ import annotations

import logging
import time
from typing import Any
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from research_core.agents.orchestration.budgets import BudgetLimits, check_execution_budget
from research_core.agents.orchestration.development_supervisor import build_development_supervisor_graph
from research_core.agents.orchestration.nodes.specialists import SpecialistServicesBundle
from research_core.agents.orchestration.research_supervisor import build_research_supervisor_graph
from research_core.agents.orchestration.routing import route_master_intent
from research_core.agents.orchestration.state import OrchestrationState
from research_core.agents.orchestration.telemetry import OrchestrationTelemetryEmitter

logger = logging.getLogger(__name__)


def build_master_supervisor_graph(services: SpecialistServicesBundle | None = None):
    """Compile the hierarchical Master Supervisor -> Research/Development Supervisor LangGraph."""
    bundle = services or SpecialistServicesBundle()
    research_subgraph = build_research_supervisor_graph(bundle)
    development_subgraph = build_development_supervisor_graph(bundle)

    def master_classify(state: OrchestrationState) -> dict[str, Any]:
        payload = state.get("input_payload") or {}
        plan = route_master_intent(
            requested_intent=state.get("intent") or payload.get("intent"),
            query=str(payload.get("query") or ""),
            has_papers=bool(payload.get("analysis_ids") or payload.get("papers")),
            has_context_package=bool(state.get("context_package_id") or payload.get("development_workspace_id")),
        )
        bundle.emit(
            "supervisor_selected",
            {
                "supervisor": plan.supervisor,
                "intent": plan.intent,
                "deterministic": plan.deterministic,
                "reason": plan.reason,
                "planned_agents": plan.agents,
            },
        )
        return {
            "intent": plan.intent,
            "selected_supervisor": plan.supervisor,
            "execution_plan": plan.execution_plan,
            "status": "running",
            "iterations": int(state.get("iterations") or 0) + 1,
        }

    def route_from_master(state: OrchestrationState) -> str:
        ok, reason = check_execution_budget(
            iterations=int(state.get("iterations") or 0),
            tool_calls=int(state.get("tool_calls") or 0),
        )
        if not ok:
            return "master_aggregate"
        sup = state.get("selected_supervisor")
        if sup == "development_supervisor":
            return "development_supervisor"
        return "research_supervisor"

    def after_research(state: OrchestrationState) -> str:
        if state.get("status") in {"failed", "cancelled"}:
            return "master_aggregate"
        if state.get("selected_supervisor") == "hybrid" and (
            state.get("context_package_id") or (state.get("input_payload") or {}).get("development_workspace_id")
        ):
            ok, _ = check_execution_budget(
                iterations=int(state.get("iterations") or 0),
                tool_calls=int(state.get("tool_calls") or 0),
            )
            if ok:
                return "development_supervisor"
        return "master_aggregate"

    def master_aggregate(state: OrchestrationState) -> dict[str, Any]:
        inter = state.get("intermediate_results") or {}
        errors = list(state.get("errors") or [])
        failed = list(state.get("failed_steps") or [])
        completed = list(state.get("completed_steps") or [])

        final_status = state.get("status") or "completed"
        if final_status == "running":
            if failed and completed:
                final_status = "partial"
            elif failed:
                final_status = "failed"
            else:
                final_status = "completed"

        final_payload = {
            "task_id": state.get("task_id"),
            "correlation_id": state.get("correlation_id"),
            "intent": state.get("intent"),
            "selected_supervisor": state.get("selected_supervisor"),
            "completed_steps": completed,
            "failed_steps": failed,
            "analysis_report_ids": list(dict.fromkeys(state.get("analysis_report_ids") or [])),
            "gap_report_id": state.get("gap_report_id"),
            "comparison_report_id": state.get("comparison_report_id"),
            "citations": inter.get("reviewed_citations") or state.get("citations") or [],
            "gap_synthesis": inter.get("gap_synthesis"),
            "cross_paper_result": inter.get("cross_paper_result"),
            "development_action": inter.get("development_action"),
            "copilot_revision_proposal": inter.get("copilot_revision_proposal"),
            "recovered_context_package": (
                {
                    "id": inter["recovered_context_package"].get("id"),
                    "version": (inter["recovered_context_package"].get("active_version") or {}).get("version_number"),
                    "digest": (inter["recovered_context_package"].get("active_version") or {}).get("content_checksum"),
                }
                if inter.get("recovered_context_package")
                else None
            ),
            "approval_required": bool(state.get("approval_required", False)),
            "approval_status": state.get("approval_status"),
            "errors": errors,
        }
        bundle.emit(
            "task_completed" if final_status in {"completed", "partial"} else "task_failed",
            {"status": final_status, "completed_steps": completed, "failed_steps": failed},
        )
        return {
            "status": final_status,
            "final_result": final_payload,
        }

    graph = StateGraph(OrchestrationState)
    graph.add_node("master_classify", master_classify)
    graph.add_node("research_supervisor", research_subgraph)
    graph.add_node("development_supervisor", development_subgraph)
    graph.add_node("master_aggregate", master_aggregate)

    graph.add_edge(START, "master_classify")
    graph.add_conditional_edges(
        "master_classify",
        route_from_master,
        {
            "research_supervisor": "research_supervisor",
            "development_supervisor": "development_supervisor",
            "master_aggregate": "master_aggregate",
        },
    )
    graph.add_conditional_edges(
        "research_supervisor",
        after_research,
        {
            "development_supervisor": "development_supervisor",
            "master_aggregate": "master_aggregate",
        },
    )
    graph.add_edge("development_supervisor", "master_aggregate")
    graph.add_edge("master_aggregate", END)

    return graph.compile()


class HierarchicalOrchestrationRunner:
    """Persistent task runner wrapping the compiled Master Supervisor LangGraph."""

    def __init__(
        self,
        *,
        services: SpecialistServicesBundle | None = None,
    ) -> None:
        self.services = services or SpecialistServicesBundle()

    def run_task(
        self,
        *,
        owner_id: str,
        intent: str = "",
        domain: str = "general",
        project_id: str | None = None,
        idempotency_key: str | None = None,
        input_payload: dict[str, Any] | None = None,
        context_package_id: str | None = None,
        context_package_version: int | None = None,
        context_snapshot_digest: str | None = None,
        existing_task_id: str | None = None,
    ) -> dict[str, Any]:
        payload = dict(input_payload or {})
        correlation_id = str(uuid4())
        limits = BudgetLimits.from_settings()

        task = (
            self.services.orch_repo.get_task(owner_id, existing_task_id)
            if existing_task_id
            else None
        )
        if task is None:
            task = self.services.orch_repo.create_task(
                owner_id=owner_id,
                correlation_id=correlation_id,
                intent=intent or str(payload.get("intent") or "auto"),
                domain=domain,
                project_id=project_id,
                idempotency_key=idempotency_key,
                input_payload=payload,
                context_package_id=context_package_id,
                context_snapshot_digest=context_snapshot_digest,
                token_budget={"max_tokens": limits.max_tokens},
                execution_budget=limits.to_dict(),
            )
            if task.get("status") in {"completed", "partial", "failed"} and task.get("final_result") is not None:
                return task

        emitter = OrchestrationTelemetryEmitter(
            task_id=task["id"],
            owner_id=owner_id,
            repo=self.services.orch_repo,
        )
        self.services.telemetry = emitter
        emitter.emit("task_started", {"intent": task["intent"], "correlation_id": task["correlation_id"]})
        self.services.orch_repo.update_task(owner_id, task["id"], status="running")

        graph = build_master_supervisor_graph(self.services)
        initial_state: OrchestrationState = {
            "task_id": task["id"],
            "correlation_id": task["correlation_id"],
            "user_id": owner_id,
            "project_id": project_id,
            "intent": intent or str(payload.get("intent") or ""),
            "domain": domain,
            "input_payload": payload,
            "context_package_id": context_package_id,
            "context_package_version": context_package_version,
            "context_snapshot_digest": context_snapshot_digest,
            "selected_agents": [],
            "completed_steps": [],
            "failed_steps": [],
            "analysis_report_ids": [],
            "evidence_references": [],
            "citations": [],
            "provider_usage": [],
            "intermediate_results": {},
            "errors": [],
            "iterations": 0,
            "tool_calls": 0,
            "status": "running",
        }
        t0 = time.perf_counter()
        try:
            out_state = graph.invoke(initial_state)
        except Exception as exc:
            logger.exception("Hierarchical task execution crashed task_id=%s", task["id"])
            emitter.emit("task_failed", {"error": str(exc)[:300]})
            return self.services.orch_repo.update_task(
                owner_id,
                task["id"],
                status="failed",
                error_category=type(exc).__name__,
                error_message=str(exc)[:600],
            )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        final_res = dict(out_state.get("final_result") or {})
        final_res["elapsed_ms"] = elapsed_ms
        return self.services.orch_repo.update_task(
            owner_id,
            task["id"],
            status=str(out_state.get("status") or "completed"),
            selected_supervisor=out_state.get("selected_supervisor"),
            selected_agents=list(dict.fromkeys(out_state.get("selected_agents") or [])),
            execution_plan=list(out_state.get("execution_plan") or []),
            completed_steps=list(out_state.get("completed_steps") or []),
            failed_steps=list(out_state.get("failed_steps") or []),
            provider_usage=list(out_state.get("provider_usage") or []),
            final_result=final_res,
            approval_required=bool(out_state.get("approval_required", False)),
            approval_status=out_state.get("approval_status"),
            error_message=(
                "; ".join(e.get("message", "") for e in (out_state.get("errors") or []))[:1000]
                if out_state.get("errors")
                else None
            ),
        )
