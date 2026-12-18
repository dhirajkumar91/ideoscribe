"""LangGraph node handling optional bounded repair proposals and researcher approval gate."""

from __future__ import annotations

from typing import Any, Callable

from research_core.agents.code_generation import CodeWorkspaceGraphState, _emit
from research_core.services.code_generation.code_generation_service import CodeGenerationService


def make_code_review_node(
    service: CodeGenerationService,
) -> Callable[[CodeWorkspaceGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def code_review_node(state: CodeWorkspaceGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        owner_id = str(state.get("owner_id") or "").strip()
        cp = dict(state.get("code_project") or {})
        val = dict(state.get("validation_report") or cp.get("validation_report") or {})
        proposal = state.get("repair_proposal")

        if (not val.get("valid", True)) and state.get("attempt_repair_on_error") and not proposal:
            _emit(writer, "agent_status", {"status": "Proposing bounded repair without overwriting original code..."}, events)
            proposal = service.propose_repair(owner_id=owner_id, code_project_id=cp["id"])
            _emit(
                writer,
                "tool_result",
                {"tool": "code_repair_proposal", "status": proposal.get("status"), "changed_files": proposal.get("changed_files", [])},
                events,
            )

        decision = str(state.get("review_decision") or "pending")
        if decision == "approved":
            approved = service.approve_code_project(
                owner_id=owner_id,
                code_project_id=cp["id"],
                review_notes=str(state.get("review_notes") or ""),
            )
            _emit(writer, "tool_result", {"tool": "code_review", "review_status": "approved"}, events)
            return {
                "code_project": approved,
                "repair_proposal": proposal,
                "stage": "code_approved",
                "status": "completed",
                "events": events,
            }
        if decision == "rejected":
            _emit(writer, "tool_result", {"tool": "code_review", "review_status": "rejected"}, events)
            return {
                "repair_proposal": proposal,
                "stage": "code_rejected",
                "status": "rejected",
                "events": events,
            }

        _emit(writer, "agent_status", {"status": "Generated code validated; awaiting researcher review and approval."}, events)
        return {
            "repair_proposal": proposal,
            "stage": "code_review",
            "status": "awaiting_researcher_review",
            "events": events,
        }

    return code_review_node


def create_code_workspace_graph(
    service: CodeGenerationService,
    *,
    checkpointer: Any | None = None,
):
    from langgraph.graph import END, START, StateGraph

    from research_core.agents.code_generation import make_code_generation_node

    def _entry_router(state: CodeWorkspaceGraphState) -> str:
        if state.get("code_project") and state.get("review_decision") in {"approved", "rejected"}:
            return "code_review"
        return "code_generation"

    graph = StateGraph(CodeWorkspaceGraphState)
    graph.add_node("code_generation", make_code_generation_node(service))
    graph.add_node("code_review", make_code_review_node(service))

    graph.add_conditional_edges(
        START,
        _entry_router,
        {"code_generation": "code_generation", "code_review": "code_review"},
    )
    graph.add_edge("code_generation", "code_review")
    graph.add_edge("code_review", END)
    return graph.compile(checkpointer=checkpointer)
