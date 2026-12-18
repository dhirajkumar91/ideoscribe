"""LangGraph human approval gate node prior to sandboxed execution submission."""

from __future__ import annotations

from typing import Any, Callable

from research_core.agents.execution_preflight import ExecutionWorkspaceGraphState, _emit


def make_execution_approval_node() -> Callable[[ExecutionWorkspaceGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def execution_approval_node(state: ExecutionWorkspaceGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        preflight = dict(state.get("preflight") or {})

        if not preflight.get("eligible"):
            return {
                "stage": "execution_approval",
                "status": state.get("status") or "rejected",
                "events": events,
            }

        decision = str(state.get("execution_decision") or "pending").strip().lower()
        if decision == "rejected":
            _emit(writer, "tool_result", {"tool": "execution_approval", "decision": "rejected"}, events)
            return {
                "stage": "execution_rejected",
                "status": "rejected",
                "error": str(state.get("approval_notes") or "Execution rejected by researcher."),
                "events": events,
            }

        if decision != "approved":
            _emit(
                writer,
                "agent_status",
                {"status": "Pre-flight checks passed; awaiting researcher approval to enqueue sandboxed execution."},
                events,
            )
            return {
                "stage": "execution_approval",
                "status": "awaiting_execution_approval",
                "events": events,
            }

        if preflight.get("gpu_requested") and not preflight.get("gpu_confirmed"):
            _emit(
                writer,
                "agent_status",
                {"status": "GPU execution requires explicit researcher confirmation before queueing."},
                events,
            )
            return {
                "stage": "execution_approval",
                "status": "awaiting_execution_approval",
                "events": events,
            }

        _emit(writer, "tool_result", {"tool": "execution_approval", "decision": "approved"}, events)
        return {
            "stage": "execution_approved",
            "status": "approved_for_submission",
            "events": events,
        }

    return execution_approval_node
