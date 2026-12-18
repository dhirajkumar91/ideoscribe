"""LangGraph node that enqueues an approved execution job without executing inline."""

from __future__ import annotations

from typing import Any, Callable

from execution.jobs.job_manager import ExecutionJobManager
from research_core.agents.execution_preflight import ExecutionWorkspaceGraphState, _emit
from research_core.schemas.execution import ExecutionRequestConfig


def make_execution_submission_node(
    manager: ExecutionJobManager,
) -> Callable[[ExecutionWorkspaceGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def execution_submission_node(state: ExecutionWorkspaceGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        owner_id = str(state.get("owner_id") or "").strip()
        code_project_id = str(state.get("code_project_id") or "").strip()
        req_cfg = ExecutionRequestConfig.model_validate(state.get("request_config") or {})

        _emit(writer, "agent_status", {"status": "Queueing verified job for background execution worker..."}, events)
        job = manager.submit_job(
            owner_id=owner_id,
            code_project_id=code_project_id,
            request=req_cfg,
            capabilities=state.get("capabilities_override"),
        )
        _emit(
            writer,
            "tool_result",
            {"tool": "execution_submission", "job_id": job["id"], "status": job["status"]},
            events,
        )
        return {
            "job_id": job["id"],
            "job": job,
            "stage": "execution_submitted",
            "status": "queued",
            "events": events,
        }

    return execution_submission_node
