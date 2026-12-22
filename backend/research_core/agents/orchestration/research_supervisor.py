"""LangGraph Research Supervisor subgraph with bounded Send() parallelism and cache-first analysis."""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from research_core.agents.orchestration.budgets import check_execution_budget
from research_core.agents.orchestration.nodes.specialists import (
    SpecialistServicesBundle,
    run_cross_paper_analyst_node,
    run_evidence_reviewer_node,
    run_gap_researcher_node,
    run_paper_analyst_node,
    run_web_researcher_query_slice,
)
from research_core.agents.orchestration.state import OrchestrationState


def build_research_supervisor_graph(services: SpecialistServicesBundle):
    """Compile the Research Domain Supervisor LangGraph StateGraph."""

    def dispatcher(state: OrchestrationState) -> dict[str, Any]:
        services.emit(
            "supervisor_selected",
            {"supervisor": "research_supervisor", "intent": state.get("intent")},
        )
        ok, reason = check_execution_budget(
            iterations=int(state.get("iterations") or 0),
            tool_calls=int(state.get("tool_calls") or 0),
        )
        if not ok:
            return {
                "status": "partial",
                "errors": [{"stage": "research_supervisor", "message": reason or "Budget limit reached"}],
            }
        return {"selected_supervisor": "research_supervisor"}

    def after_dispatcher(state: OrchestrationState) -> str | list[Send]:
        if state.get("status") == "partial":
            return "evidence_reviewer"
        payload = state.get("input_payload") or {}
        intent = state.get("intent") or "research_gap_analysis"
        has_papers = bool(payload.get("analysis_ids") or payload.get("papers"))

        if intent == "research_assisted_chat" and not has_papers:
            queries = list(payload.get("search_queries") or [payload.get("query") or "scientific research evidence"])[:3]
            return [
                Send(
                    "web_researcher",
                    {
                        "query": q,
                        "mode": payload.get("search_mode", "standard"),
                        "include_academic": True,
                    },
                )
                for q in queries
                if str(q).strip()
            ] or "evidence_reviewer"
        return "paper_analyst"

    def after_paper_analyst(state: OrchestrationState) -> str | list[Send]:
        if state.get("status") == "partial":
            return "evidence_reviewer"
        ok, _ = check_execution_budget(
            iterations=int(state.get("iterations") or 0),
            tool_calls=int(state.get("tool_calls") or 0),
        )
        if not ok:
            return "evidence_reviewer"

        intent = state.get("intent") or "research_gap_analysis"
        payload = state.get("input_payload") or {}
        if intent == "paper_analysis":
            return "evidence_reviewer"
        if intent == "cross_paper_analysis":
            return "cross_paper_analyst"

        # Gap analysis optionally fans out web_researcher queries in parallel alongside gap_researcher
        queries = [str(q).strip() for q in (payload.get("search_queries") or []) if str(q).strip()][:2]
        if queries:
            sends: list[Send] = [
                Send("gap_researcher", state),
                *[
                    Send(
                        "web_researcher",
                        {
                            "query": q,
                            "mode": payload.get("search_mode", "standard"),
                            "include_academic": False,
                        },
                    )
                    for q in queries
                ],
            ]
            return sends
        return "gap_researcher"

    graph = StateGraph(OrchestrationState)
    graph.add_node("dispatcher", dispatcher)
    graph.add_node("paper_analyst", lambda st: run_paper_analyst_node(st, services))
    graph.add_node("web_researcher", lambda st: run_web_researcher_query_slice(st, services))
    graph.add_node("gap_researcher", lambda st: run_gap_researcher_node(st, services))
    graph.add_node("cross_paper_analyst", lambda st: run_cross_paper_analyst_node(st, services))
    graph.add_node("evidence_reviewer", lambda st: run_evidence_reviewer_node(st, services))

    graph.add_edge(START, "dispatcher")
    graph.add_conditional_edges(
        "dispatcher",
        after_dispatcher,
        ["paper_analyst", "web_researcher", "evidence_reviewer"],
    )
    graph.add_conditional_edges(
        "paper_analyst",
        after_paper_analyst,
        ["gap_researcher", "cross_paper_analyst", "web_researcher", "evidence_reviewer"],
    )
    graph.add_edge("gap_researcher", "evidence_reviewer")
    graph.add_edge("cross_paper_analyst", "evidence_reviewer")
    graph.add_edge("web_researcher", "evidence_reviewer")
    graph.add_edge("evidence_reviewer", END)

    return graph.compile()
