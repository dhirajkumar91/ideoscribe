"""LangGraph node comparing candidates and pausing for researcher review."""

from __future__ import annotations

from typing import Any, Callable

from research_core.agents.architecture_design import ArchitectureWorkspaceGraphState, _emit
from research_core.services.model_management.architecture_comparator import compare_architectures


def make_architecture_review_node() -> Callable[[ArchitectureWorkspaceGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def architecture_review_node(state: ArchitectureWorkspaceGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        candidates = list(state.get("candidates") or [])

        _emit(writer, "agent_status", {"status": "Comparing validated architecture candidates for researcher review..."}, events)
        comparison = compare_architectures(candidates) if len(candidates) >= 2 else {
            "candidate_count": len(candidates),
            "candidates": candidates,
            "measured_performance_available": False,
        }
        _emit(
            writer,
            "tool_result",
            {
                "tool": "architecture_review",
                "status": "awaiting_researcher_review",
                "candidate_count": len(candidates),
            },
            events,
        )
        decision = state.get("review_decision") or "pending"
        next_status = (
            "running"
            if decision in {"approved", "rejected", "revision_requested"} and state.get("selected_model_design_id")
            else "awaiting_researcher_review"
        )
        return {
            "comparison_report": comparison,
            "review_decision": decision,
            "stage": "architecture_review",
            "status": next_status,
            "events": events,
        }

    return architecture_review_node
