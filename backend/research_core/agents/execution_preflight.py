"""LangGraph node performing Phase 6 pre-execution eligibility and runtime capability checks."""

from __future__ import annotations

from typing import Any, Callable, TypedDict

from execution.jobs.eligibility import validate_execution_eligibility
from execution.jobs.job_manager import ExecutionJobManager
from research_core.schemas.execution import ExecutionRequestConfig


class ExecutionWorkspaceGraphState(TypedDict, total=False):
    owner_id: str
    project_id: str
    code_project_id: str
    request_config: dict[str, Any]
    capabilities_override: dict[str, Any] | None
    preflight: dict[str, Any]
    execution_decision: str  # pending | approved | rejected
    approval_notes: str
    job_id: str
    job: dict[str, Any]
    logs_summary: dict[str, Any]
    artifacts_summary: dict[str, Any]
    stage: str
    status: str
    error: str
    events: list[dict[str, Any]]


def _emit(writer: Any, event_type: str, payload: dict[str, Any], events: list[dict[str, Any]]) -> None:
    event = {"type": event_type, "data": payload}
    events.append(event)
    if writer is not None:
        writer(event)


def make_execution_preflight_node(
    manager: ExecutionJobManager,
) -> Callable[[ExecutionWorkspaceGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def execution_preflight_node(state: ExecutionWorkspaceGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        owner_id = str(state.get("owner_id") or "").strip()
        project_id = str(state.get("project_id") or "").strip()
        code_project_id = str(state.get("code_project_id") or "").strip()

        _emit(writer, "agent_status", {"status": "Validating code, dataset, environment, and sandbox runtime capabilities..."}, events)
        try:
            req_cfg = ExecutionRequestConfig.model_validate(state.get("request_config") or {})
            eligible = validate_execution_eligibility(
                repo=manager._repo,
                owner_id=owner_id,
                code_project_id=code_project_id,
                request=req_cfg,
                executor=manager._executor,
                capabilities=state.get("capabilities_override"),
                expected_project_id=project_id or None,
            )
            preflight_summary = {
                "eligible": True,
                "code_project_id": eligible["code_project"]["id"],
                "project_id": eligible["code_project"]["project_id"],
                "code_generation_version_id": eligible["code_version"]["id"],
                "dataset_version_id": eligible["dataset_version"]["id"],
                "dataset_split_id": eligible["dataset_split"]["id"],
                "environment_id": eligible["environment"]["id"],
                "framework": eligible["code_project"]["framework"],
                "gpu_requested": req_cfg.gpu_requested,
                "gpu_confirmed": req_cfg.gpu_confirmed,
                "capabilities": eligible["capabilities"],
                "provenance": eligible["provenance"],
            }
            _emit(writer, "tool_result", {"tool": "execution_preflight", "eligible": True}, events)
            return {
                "preflight": preflight_summary,
                "stage": "execution_preflight",
                "status": "preflight_passed",
                "events": events,
            }
        except Exception as exc:
            err = str(exc)
            _emit(writer, "tool_result", {"tool": "execution_preflight", "eligible": False, "error": err}, events)
            return {
                "preflight": {"eligible": False, "error": err},
                "stage": "execution_preflight",
                "status": "rejected",
                "error": err,
                "events": events,
            }

    return execution_preflight_node
