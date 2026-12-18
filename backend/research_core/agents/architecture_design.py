"""LangGraph node for loading approved context, proposing candidates, and validating them."""

from __future__ import annotations

from typing import Any, Callable, Literal, TypedDict

from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.services.model_management.architecture_comparator import compare_architectures
from research_core.services.model_management.model_design_service import ModelDesignService


class ArchitectureWorkspaceGraphState(TypedDict, total=False):
    owner_id: str
    project_id: str
    scope: Literal["project", "selected"]
    solution_id: str
    methodology_id: str | None
    dataset_version_id: str | None
    environment_id: str | None
    domain_id: str
    framework: str
    strategies: list[str] | None
    candidates: list[dict[str, Any]]
    comparison_report: dict[str, Any] | None
    selected_model_design_id: str | None
    review_decision: Literal["pending", "approved", "revision_requested", "rejected"]
    review_notes: str
    reviewed_design: dict[str, Any] | None
    stage: str
    status: Literal["running", "awaiting_researcher_review", "revision_requested", "rejected", "completed"]
    events: list[dict[str, Any]]


def _emit(writer: Any, event: str, data: dict[str, Any], events: list[dict[str, Any]]) -> None:
    payload = {"event": event, "data": data}
    events.append(payload)
    try:
        writer(payload)
    except Exception:  # noqa: BLE001
        pass


def make_architecture_design_node(
    service: ModelDesignService,
) -> Callable[[ArchitectureWorkspaceGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def architecture_design_node(state: ArchitectureWorkspaceGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        owner_id = str(state.get("owner_id") or "").strip()
        project_id = str(state.get("project_id") or "").strip()
        scope = state.get("scope") or "project"
        ctx = OwnershipContext(owner_id=owner_id, project_id=project_id, scope=scope)
        authorize_resource_access(
            ctx,
            ResourceOwnershipRecord(
                resource_id=project_id,
                resource_type="project",
                owner_id=owner_id,
                project_id=project_id,
            ),
        )

        solution_id = str(state.get("solution_id") or "").strip()
        _emit(
            writer,
            "agent_status",
            {"status": "Loading approved methodology, dataset, and proposing model architectures..."},
            events,
        )
        _emit(
            writer,
            "tool_start",
            {"tool": "architecture_design", "arguments": {"solution_id": solution_id}},
            events,
        )

        candidates = service.generate_candidates(
            owner_id=owner_id,
            solution_id=solution_id,
            methodology_id=state.get("methodology_id"),
            dataset_version_id=state.get("dataset_version_id"),
            environment_id=state.get("environment_id"),
            domain_id=str(state.get("domain_id") or "general"),
            framework=str(state.get("framework") or "pytorch"),
            strategies=state.get("strategies"),
        )

        _emit(
            writer,
            "tool_result",
            {
                "tool": "architecture_design",
                "status": "proposed",
                "candidate_count": len(candidates),
            },
            events,
        )
        return {
            "candidates": candidates,
            "stage": "architecture_proposed",
            "status": "running",
            "events": events,
        }

    return architecture_design_node
