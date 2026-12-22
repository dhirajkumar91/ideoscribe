"""LangGraph Development Domain Supervisor subgraph enforcing immutable context and approval gates."""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from research_core.agents.orchestration.budgets import check_execution_budget
from research_core.agents.orchestration.nodes.specialists import (
    SpecialistServicesBundle,
    run_development_planner_node,
    run_development_specialist_node,
)
from research_core.agents.orchestration.state import OrchestrationState


def build_development_supervisor_graph(services: SpecialistServicesBundle):
    """Compile the Development Domain Supervisor LangGraph StateGraph."""

    def dev_entry(state: OrchestrationState) -> dict[str, Any]:
        services.emit(
            "supervisor_selected",
            {"supervisor": "development_supervisor", "intent": state.get("intent")},
        )
        ok, reason = check_execution_budget(
            iterations=int(state.get("iterations") or 0),
            tool_calls=int(state.get("tool_calls") or 0),
        )
        if not ok:
            return {
                "status": "partial",
                "errors": [{"stage": "development_supervisor", "message": reason or "Budget exceeded"}],
            }
        return {"selected_supervisor": "development_supervisor"}

    def route_after_planner(state: OrchestrationState) -> str:
        if state.get("status") in {"failed", "partial", "cancelled"}:
            return END
        return "development_specialist"

    graph = StateGraph(OrchestrationState)
    graph.add_node("dev_entry", dev_entry)
    graph.add_node("development_planner", lambda st: run_development_planner_node(st, services))
    graph.add_node("development_specialist", lambda st: run_development_specialist_node(st, services))

    graph.add_edge(START, "dev_entry")
    graph.add_edge("dev_entry", "development_planner")
    graph.add_conditional_edges(
        "development_planner",
        route_after_planner,
        {"development_specialist": "development_specialist", END: END},
    )
    graph.add_edge("development_specialist", END)

    return graph.compile()
