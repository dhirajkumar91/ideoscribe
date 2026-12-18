"""LangGraph node generating and validating a research code project from an approved ModelDesign."""

from __future__ import annotations

from typing import Any, Callable, Literal, TypedDict

from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.services.code_generation.code_generation_service import CodeGenerationService


class CodeWorkspaceGraphState(TypedDict, total=False):
    owner_id: str
    project_id: str
    scope: Literal["project", "selected"]
    model_design_id: str
    dataset_split_id: str | None
    code_project: dict[str, Any]
    code_version: dict[str, Any]
    validation_report: dict[str, Any]
    repair_proposal: dict[str, Any] | None
    attempt_repair_on_error: bool
    review_decision: Literal["pending", "approved", "rejected"]
    review_notes: str
    stage: str
    status: Literal["running", "awaiting_researcher_review", "rejected", "completed"]
    events: list[dict[str, Any]]


def _emit(writer: Any, event: str, data: dict[str, Any], events: list[dict[str, Any]]) -> None:
    payload = {"event": event, "data": data}
    events.append(payload)
    try:
        writer(payload)
    except Exception:  # noqa: BLE001
        pass


def make_code_generation_node(
    service: CodeGenerationService,
) -> Callable[[CodeWorkspaceGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def code_generation_node(state: CodeWorkspaceGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        owner_id = str(state.get("owner_id") or "").strip()
        project_id = str(state.get("project_id") or "").strip()
        scope = state.get("scope") or "project"
        model_design_id = str(state.get("model_design_id") or "").strip()

        ctx = OwnershipContext(owner_id=owner_id, project_id=project_id, scope=scope)
        authorize_resource_access(
            ctx,
            ResourceOwnershipRecord(
                resource_id=model_design_id,
                resource_type="model",
                owner_id=owner_id,
                project_id=project_id,
            ),
        )

        _emit(writer, "agent_status", {"status": "Generating research source code from approved architecture..."}, events)
        _emit(writer, "tool_start", {"tool": "code_generation", "arguments": {"model_design_id": model_design_id}}, events)

        created = service.generate_from_approved_model(
            owner_id=owner_id,
            model_design_id=model_design_id,
            dataset_split_id=state.get("dataset_split_id"),
        )
        cp = created["code_project"]
        ver = created["version"]
        validation = cp.get("validation_report") or {}

        _emit(
            writer,
            "tool_result",
            {
                "tool": "code_generation",
                "code_project_id": cp["id"],
                "validation_status": cp["validation_status"],
            },
            events,
        )
        return {
            "code_project": cp,
            "code_version": ver,
            "validation_report": validation,
            "stage": "code_generated",
            "status": "running",
            "events": events,
        }

    return code_generation_node
