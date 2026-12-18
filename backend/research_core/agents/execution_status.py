"""LangGraph node summarizing execution status, bounded logs, artifacts, and errors."""

from __future__ import annotations

from typing import Any, Callable

from execution.jobs.job_manager import ExecutionJobManager
from research_core.agents.execution_preflight import (
    ExecutionWorkspaceGraphState,
    _emit,
    make_execution_preflight_node,
)
from research_core.agents.execution_approval import make_execution_approval_node
from research_core.agents.execution_submission import make_execution_submission_node


def make_execution_status_node(
    manager: ExecutionJobManager,
) -> Callable[[ExecutionWorkspaceGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def execution_status_node(state: ExecutionWorkspaceGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        owner_id = str(state.get("owner_id") or "").strip()
        job_id = str(state.get("job_id") or (state.get("job") or {}).get("id") or "").strip()

        if not job_id:
            return {"stage": "execution_status", "status": state.get("status") or "idle", "events": events}

        _emit(writer, "agent_status", {"status": f"Inspecting sandboxed execution job '{job_id}'..."}, events)
        job = manager.get_job(owner_id, job_id)
        logs = manager.list_logs(owner_id, job_id, after_seq=0, limit=50)
        artifacts = manager.list_artifacts(owner_id, job_id)

        _emit(
            writer,
            "tool_result",
            {
                "tool": "execution_status",
                "job_id": job_id,
                "status": job["status"],
                "artifact_count": len(artifacts.get("artifacts") or []),
            },
            events,
        )
        return {
            "job": job,
            "logs_summary": logs,
            "artifacts_summary": artifacts,
            "stage": "execution_status",
            "status": job["status"],
            "events": events,
        }

    return execution_status_node


def create_execution_workspace_graph(
    manager: ExecutionJobManager,
    *,
    checkpointer: Any | None = None,
):
    from langgraph.graph import END, START, StateGraph

    def _entry_router(state: ExecutionWorkspaceGraphState) -> str:
        if state.get("job_id"):
            return "execution_status"
        if (state.get("preflight") or {}).get("eligible") and state.get("execution_decision") in {"approved", "rejected"}:
            return "execution_approval"
        return "execution_preflight"

    def _after_preflight(state: ExecutionWorkspaceGraphState) -> str:
        if (state.get("preflight") or {}).get("eligible"):
            return "execution_approval"
        return END

    def _after_approval(state: ExecutionWorkspaceGraphState) -> str:
        if state.get("status") == "approved_for_submission":
            return "execution_submission"
        return END

    graph = StateGraph(ExecutionWorkspaceGraphState)
    graph.add_node("execution_preflight", make_execution_preflight_node(manager))
    graph.add_node("execution_approval", make_execution_approval_node())
    graph.add_node("execution_submission", make_execution_submission_node(manager))
    graph.add_node("execution_status", make_execution_status_node(manager))

    graph.add_conditional_edges(
        START,
        _entry_router,
        {
            "execution_preflight": "execution_preflight",
            "execution_approval": "execution_approval",
            "execution_status": "execution_status",
        },
    )
    graph.add_conditional_edges(
        "execution_preflight",
        _after_preflight,
        {"execution_approval": "execution_approval", END: END},
    )
    graph.add_conditional_edges(
        "execution_approval",
        _after_approval,
        {"execution_submission": "execution_submission", END: END},
    )
    graph.add_edge("execution_submission", "execution_status")
    graph.add_edge("execution_status", END)
    return graph.compile(checkpointer=checkpointer)
