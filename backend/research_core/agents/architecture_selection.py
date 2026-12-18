"""LangGraph node applying explicit researcher approval, rejection, or revision decision."""

from __future__ import annotations

from typing import Any, Callable

from research_core.agents.architecture_design import ArchitectureWorkspaceGraphState, _emit
from research_core.agents.architecture_review import make_architecture_review_node
from research_core.services.model_management.model_design_service import ModelDesignService


def make_architecture_selection_node(
    service: ModelDesignService,
) -> Callable[[ArchitectureWorkspaceGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def architecture_selection_node(state: ArchitectureWorkspaceGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        owner_id = str(state.get("owner_id") or "").strip()
        design_id = str(state.get("selected_model_design_id") or "").strip()
        decision = str(state.get("review_decision") or "pending")
        notes = str(state.get("review_notes") or "")

        if decision not in {"approved", "rejected", "revision_requested"} or not design_id:
            return {
                "stage": "architecture_review",
                "status": "awaiting_researcher_review",
                "events": events,
            }

        _emit(
            writer,
            "agent_status",
            {"status": f"Recording researcher decision ({decision}) for model architecture..."},
            events,
        )
        updated = service.review_model_design(
            owner_id=owner_id,
            model_design_id=design_id,
            status=decision,
            review_notes=notes,
        )
        _emit(
            writer,
            "tool_result",
            {
                "tool": "architecture_selection",
                "model_design_id": design_id,
                "review_status": updated["review_status"],
            },
            events,
        )
        final_status = "completed" if decision == "approved" else decision
        return {
            "reviewed_design": updated,
            "stage": "architecture_selection_complete",
            "status": final_status,
            "events": events,
        }

    return architecture_selection_node


def create_architecture_workspace_graph(
    service: ModelDesignService,
    *,
    checkpointer: Any | None = None,
):
    """Compile the human-in-the-loop architecture design, compare, and review graph."""
    from langgraph.graph import END, START, StateGraph

    from research_core.agents.architecture_design import make_architecture_design_node

    def _entry_router(state: ArchitectureWorkspaceGraphState) -> str:
        if state.get("selected_model_design_id") and state.get("review_decision") in {
            "approved",
            "rejected",
            "revision_requested",
        }:
            return "architecture_selection"
        if state.get("candidates"):
            return "architecture_review"
        return "architecture_design"

    def _after_review(state: ArchitectureWorkspaceGraphState) -> str:
        if state.get("selected_model_design_id") and state.get("review_decision") in {
            "approved",
            "rejected",
            "revision_requested",
        }:
            return "architecture_selection"
        return END

    graph = StateGraph(ArchitectureWorkspaceGraphState)
    graph.add_node("architecture_design", make_architecture_design_node(service))
    graph.add_node("architecture_review", make_architecture_review_node())
    graph.add_node("architecture_selection", make_architecture_selection_node(service))

    graph.add_conditional_edges(
        START,
        _entry_router,
        {
            "architecture_design": "architecture_design",
            "architecture_review": "architecture_review",
            "architecture_selection": "architecture_selection",
        },
    )
    graph.add_edge("architecture_design", "architecture_review")
    graph.add_conditional_edges(
        "architecture_review",
        _after_review,
        {"architecture_selection": "architecture_selection", END: END},
    )
    graph.add_edge("architecture_selection", END)
    return graph.compile(checkpointer=checkpointer)
