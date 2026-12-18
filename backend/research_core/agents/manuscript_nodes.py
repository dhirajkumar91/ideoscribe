"""Reusable LangGraph orchestration nodes for Phase 9 Scientific Manuscript workflows.

Nodes orchestrate ManuscriptRegistry services, preserve the platform streaming
event contract, enforce project ownership, and stop at explicit human review
and approval gates rather than self-approving or publishing autonomously.
"""

from __future__ import annotations

from typing import Any, Callable, Literal, TypedDict

from research_core.ownership import OwnershipContext
from research_core.services.manuscript.manuscript_registry import ManuscriptRegistry
from research_core.services.manuscript.schemas import (
    CitationValidateInput,
    FigureGenerateInput,
    ManuscriptExportInput,
    OutlineGenerateInput,
    SectionGenerateInput,
    TableGenerateInput,
)


class ManuscriptGraphState(TypedDict, total=False):
    owner_id: str
    project_id: str
    scope: Literal["project", "selected"]
    manuscript_id: str
    section_id: str
    manuscript_bundle: dict[str, Any]
    evidence_report: dict[str, Any]
    outline_sections: list[dict[str, Any]]
    generated_section: dict[str, Any]
    citation_validation: dict[str, Any]
    claim_validation: dict[str, Any]
    generated_artifact: dict[str, Any]
    export_result: dict[str, Any]
    export_format: Literal["markdown", "latex", "docx", "pdf"]
    include_planned_sections: bool
    figure_type: str
    table_type: str
    researcher_approved: bool
    status: Literal["running", "awaiting_researcher_review", "completed"]
    events: list[dict[str, Any]]


def _emit(writer: Any, event: str, data: dict[str, Any], events: list[dict[str, Any]]) -> None:
    payload = {"event": event, "data": data}
    events.append(payload)
    try:
        writer(payload)
    except Exception:  # noqa: BLE001 - allows direct node testing outside LangGraph stream runtime
        pass


def _stream_writer() -> Any:
    try:
        from langgraph.config import get_stream_writer

        return get_stream_writer()
    except Exception:  # noqa: BLE001
        return lambda _x: None


def make_manuscript_context_retrieval_node(
    registry: ManuscriptRegistry,
) -> Callable[[ManuscriptGraphState], dict[str, Any]]:
    def manuscript_context_retrieval(state: ManuscriptGraphState) -> dict[str, Any]:
        events = list(state.get("events") or [])
        writer = _stream_writer()
        _emit(writer, "agent_status", {"status": "Retrieving manuscript context..."}, events)
        bundle = registry.get_manuscript_bundle(state["owner_id"], state["manuscript_id"])
        return {"manuscript_bundle": bundle, "events": events, "status": "running"}

    return manuscript_context_retrieval


def make_evidence_aggregation_node(
    registry: ManuscriptRegistry,
) -> Callable[[ManuscriptGraphState], dict[str, Any]]:
    def evidence_aggregation(state: ManuscriptGraphState) -> dict[str, Any]:
        events = list(state.get("events") or [])
        writer = _stream_writer()
        _emit(writer, "tool_start", {"tool": "evidence_aggregation"}, events)
        ctx = OwnershipContext(
            owner_id=state["owner_id"],
            project_id=state["project_id"],
            scope=state.get("scope") or "project",
        )
        agg = registry.evidence.aggregate_project_evidence(
            owner_id=state["owner_id"], project_id=state["project_id"], ownership_context=ctx
        )
        _emit(writer, "tool_result", {"tool": "evidence_aggregation", "total": agg["coverage"]["total_records"]}, events)
        return {"evidence_report": agg, "events": events, "status": "running"}

    return evidence_aggregation


def make_outline_generation_node(
    registry: ManuscriptRegistry,
) -> Callable[[ManuscriptGraphState], dict[str, Any]]:
    def outline_generation(state: ManuscriptGraphState) -> dict[str, Any]:
        events = list(state.get("events") or [])
        writer = _stream_writer()
        _emit(writer, "tool_start", {"tool": "outline_generation"}, events)
        secs = registry.generate_outline(
            state["owner_id"],
            state["manuscript_id"],
            OutlineGenerateInput(include_planned_sections=bool(state.get("include_planned_sections", False))),
        )
        _emit(writer, "tool_result", {"tool": "outline_generation", "sections": len(secs)}, events)
        return {"outline_sections": secs, "events": events, "status": "running"}

    return outline_generation


def make_section_generation_node(
    registry: ManuscriptRegistry,
) -> Callable[[ManuscriptGraphState], dict[str, Any]]:
    def section_generation(state: ManuscriptGraphState) -> dict[str, Any]:
        events = list(state.get("events") or [])
        writer = _stream_writer()
        _emit(writer, "tool_start", {"tool": "section_generation", "section_id": state.get("section_id")}, events)
        sec = registry.generate_section(
            state["owner_id"],
            state["manuscript_id"],
            state["section_id"],
            SectionGenerateInput(save_as_suggestion=True),
        )
        _emit(writer, "tool_result", {"tool": "section_generation", "status": sec.get("status")}, events)
        return {"generated_section": sec, "events": events, "status": "awaiting_researcher_review"}

    return section_generation


def make_citation_validation_node(
    registry: ManuscriptRegistry,
) -> Callable[[ManuscriptGraphState], dict[str, Any]]:
    def citation_validation(state: ManuscriptGraphState) -> dict[str, Any]:
        events = list(state.get("events") or [])
        writer = _stream_writer()
        _emit(writer, "tool_start", {"tool": "citation_validation"}, events)
        res = registry.validate_citations(state["owner_id"], state["manuscript_id"], CitationValidateInput())
        _emit(writer, "tool_result", {"tool": "citation_validation", "total": res["total_citations"]}, events)
        return {"citation_validation": res, "events": events, "status": "running"}

    return citation_validation


def make_claim_validation_node(
    registry: ManuscriptRegistry,
) -> Callable[[ManuscriptGraphState], dict[str, Any]]:
    def claim_validation(state: ManuscriptGraphState) -> dict[str, Any]:
        events = list(state.get("events") or [])
        writer = _stream_writer()
        _emit(writer, "tool_start", {"tool": "claim_validation"}, events)
        res = registry.validate_claims(state["owner_id"], state["manuscript_id"])
        _emit(writer, "tool_result", {"tool": "claim_validation", "total_claims": res["total_claims"]}, events)
        return {"claim_validation": res, "events": events, "status": "running"}

    return claim_validation


def make_figure_table_generation_node(
    registry: ManuscriptRegistry,
) -> Callable[[ManuscriptGraphState], dict[str, Any]]:
    def figure_table_generation(state: ManuscriptGraphState) -> dict[str, Any]:
        events = list(state.get("events") or [])
        writer = _stream_writer()
        _emit(writer, "tool_start", {"tool": "figure_table_generation"}, events)
        if state.get("figure_type"):
            art = registry.generate_figure(
                state["owner_id"],
                state["manuscript_id"],
                FigureGenerateInput(figure_type=state["figure_type"]),  # type: ignore[arg-type]
            )
        else:
            art = registry.generate_table(
                state["owner_id"],
                state["manuscript_id"],
                TableGenerateInput(table_type=state.get("table_type") or "main_evaluation_results"),  # type: ignore[arg-type]
            )
        _emit(writer, "tool_result", {"tool": "figure_table_generation", "artifact_id": art["id"]}, events)
        return {"generated_artifact": art, "events": events, "status": "running"}

    return figure_table_generation


def make_manuscript_review_node(
    registry: ManuscriptRegistry,
) -> Callable[[ManuscriptGraphState], dict[str, Any]]:
    def manuscript_review(state: ManuscriptGraphState) -> dict[str, Any]:
        events = list(state.get("events") or [])
        writer = _stream_writer()
        bundle = registry.get_manuscript_bundle(state["owner_id"], state["manuscript_id"])
        # Agents never self-approve; always pause for explicit researcher confirmation.
        status = "completed" if state.get("researcher_approved") else "awaiting_researcher_review"
        _emit(writer, "agent_status", {"status": f"Manuscript review gate ({status})."}, events)
        return {"manuscript_bundle": bundle, "events": events, "status": status}

    return manuscript_review


def make_manuscript_export_node(
    registry: ManuscriptRegistry,
) -> Callable[[ManuscriptGraphState], dict[str, Any]]:
    def manuscript_export(state: ManuscriptGraphState) -> dict[str, Any]:
        events = list(state.get("events") or [])
        writer = _stream_writer()
        _emit(writer, "tool_start", {"tool": "manuscript_export"}, events)
        if not state.get("researcher_approved"):
            _emit(writer, "agent_status", {"status": "Export blocked awaiting researcher approval."}, events)
            return {
                "export_result": {"status": "awaiting_researcher_approval"},
                "events": events,
                "status": "awaiting_researcher_review",
            }
        rec = registry.export_manuscript(
            state["owner_id"],
            state["manuscript_id"],
            ManuscriptExportInput(export_format=state.get("export_format") or "markdown"),
        )
        _emit(writer, "tool_result", {"tool": "manuscript_export", "export_id": rec["id"]}, events)
        return {"export_result": rec, "events": events, "status": "completed"}

    return manuscript_export
