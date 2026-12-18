"""Reusable LangGraph orchestration nodes for Phase 1 Research Lifecycle stages.

Nodes orchestrate Research Core services without embedding domain business logic,
preserve the existing streaming event contract, and stop at researcher-approval
gates before advancing from proposals to methodology generation.
"""

from __future__ import annotations

from typing import Any, Callable, Literal, TypedDict

from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.schemas.lifecycle import (
    GapVerificationReportData,
    HypothesisData,
    MethodologyData,
    SolutionDesignData,
)
from research_core.services.gap_verification import GapVerificationService
from research_core.services.hypothesis import HypothesisService
from research_core.services.methodology import MethodologyService
from research_core.services.solution_design import SolutionDesignService


class ResearchLifecycleGraphState(TypedDict, total=False):
    owner_id: str
    project_id: str
    scope: Literal["project", "selected"]
    gap_payload: dict[str, Any]
    verification_report: dict[str, Any]
    hypotheses: list[dict[str, Any]]
    approved_hypothesis: dict[str, Any] | None
    hypothesis_review_status: Literal["pending", "approved", "edited", "rejected"]
    solution_designs: list[dict[str, Any]]
    approved_solution: dict[str, Any] | None
    solution_review_status: Literal["pending", "approved", "edited", "rejected"]
    methodology: dict[str, Any] | None
    domain_id: str
    stage: str
    status: Literal["running", "awaiting_researcher_review", "rejected", "completed"]
    events: list[dict[str, Any]]


def _ownership_for_state(state: ResearchLifecycleGraphState) -> OwnershipContext:
    owner_id = str(state.get("owner_id") or "").strip()
    project_id = str(state.get("project_id") or "").strip()
    scope = state.get("scope") or "project"
    return OwnershipContext(owner_id=owner_id, project_id=project_id, scope=scope)


def _emit(writer: Any, event: str, data: dict[str, Any], events: list[dict[str, Any]]) -> None:
    payload = {"event": event, "data": data}
    events.append(payload)
    try:
        writer(payload)
    except Exception:  # noqa: BLE001 - allows direct unit invocation outside LangGraph runtime
        pass


def make_gap_verification_node(
    service: GapVerificationService,
) -> Callable[[ResearchLifecycleGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def gap_verification_node(state: ResearchLifecycleGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        ctx = _ownership_for_state(state)
        gap_payload = dict(state.get("gap_payload") or {})
        gap_payload.setdefault("project_id", state.get("project_id"))

        _emit(writer, "agent_status", {"status": "Verifying research gap against literature and web sources..."}, events)
        _emit(writer, "tool_start", {"tool": "gap_verification", "arguments": {"gap_id": gap_payload.get("gap_id")}}, events)

        report = service.verify(gap_payload, owner_id=ctx.owner_id, ownership_context=ctx)
        report_dict = report.model_dump(mode="json")

        _emit(
            writer,
            "tool_result",
            {
                "tool": "gap_verification",
                "status": report.verification_status,
                "supporting_count": report.supporting_count,
                "contradicting_count": report.contradicting_count,
                "potentially_solved_count": report.potentially_solved_count,
            },
            events,
        )
        return {
            "verification_report": report_dict,
            "stage": "gap_verification",
            "status": "running",
            "events": events,
        }

    return gap_verification_node


def make_hypothesis_generation_node(
    service: HypothesisService,
) -> Callable[[ResearchLifecycleGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def hypothesis_generation_node(state: ResearchLifecycleGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        ctx = _ownership_for_state(state)
        gap_payload = dict(state.get("gap_payload") or {})
        verification = state.get("verification_report")
        verification_model = GapVerificationReportData.model_validate(verification) if verification else None

        _emit(writer, "agent_status", {"status": "Formulating testable research hypotheses..."}, events)
        _emit(writer, "tool_start", {"tool": "hypothesis_generation", "arguments": {"source_gap_id": gap_payload.get("gap_id")}}, events)

        hypotheses = service.generate_hypotheses(
            project_id=ctx.project_id or "",
            owner_id=ctx.owner_id,
            source_gap_id=str(gap_payload.get("gap_id") or ""),
            gap_title=str(gap_payload.get("gap_title") or ""),
            gap_description=str(gap_payload.get("gap_description") or ""),
            verification_report=verification_model,
            ownership_context=ctx,
        )
        serialized = [item.model_dump(mode="json") for item in hypotheses]

        _emit(
            writer,
            "tool_result",
            {"tool": "hypothesis_generation", "status": "proposed", "count": len(serialized)},
            events,
        )
        review_status = state.get("hypothesis_review_status") or "pending"
        next_status = "running" if review_status in {"approved", "edited"} else (
            "rejected" if review_status == "rejected" else "awaiting_researcher_review"
        )
        return {
            "hypotheses": serialized,
            "hypothesis_review_status": review_status,
            "stage": "hypothesis_review",
            "status": next_status,
            "events": events,
        }

    return hypothesis_generation_node


def make_solution_design_node(
    service: SolutionDesignService,
) -> Callable[[ResearchLifecycleGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def solution_design_node(state: ResearchLifecycleGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        ctx = _ownership_for_state(state)
        approved = state.get("approved_hypothesis")
        if not approved:
            raise ValueError("Researcher must approve or select a hypothesis before solution design.")
        hypothesis = HypothesisData.model_validate(approved)
        authorize_resource_access(
            ctx,
            ResourceOwnershipRecord(
                resource_id=hypothesis.id or hypothesis.source_gap_id,
                resource_type="project",
                owner_id=hypothesis.owner_id,
                project_id=hypothesis.project_id,
            ),
        )

        _emit(writer, "agent_status", {"status": "Designing candidate solution architectures..."}, events)
        _emit(writer, "tool_start", {"tool": "solution_design", "arguments": {"hypothesis_id": hypothesis.id}}, events)

        solutions = service.generate_solutions(
            hypothesis,
            domain_id=str(state.get("domain_id") or "general"),
            ownership_context=ctx,
        )
        serialized = [item.model_dump(mode="json") for item in solutions]

        _emit(
            writer,
            "tool_result",
            {"tool": "solution_design", "status": "proposed", "count": len(serialized)},
            events,
        )
        review_status = state.get("solution_review_status") or "pending"
        next_status = "running" if review_status in {"approved", "edited"} else (
            "rejected" if review_status == "rejected" else "awaiting_researcher_review"
        )
        return {
            "solution_designs": serialized,
            "solution_review_status": review_status,
            "stage": "solution_review",
            "status": next_status,
            "events": events,
        }

    return solution_design_node


def make_methodology_generation_node(
    service: MethodologyService,
) -> Callable[[ResearchLifecycleGraphState], dict[str, Any]]:
    from langgraph.config import get_stream_writer

    def methodology_generation_node(state: ResearchLifecycleGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        ctx = _ownership_for_state(state)
        approved = state.get("approved_solution")
        if not approved:
            raise ValueError("Researcher must approve a solution design before methodology generation.")
        solution = SolutionDesignData.model_validate(approved)

        _emit(writer, "agent_status", {"status": "Building experiment-ready methodology..."}, events)
        _emit(writer, "tool_start", {"tool": "methodology_generation", "arguments": {"solution_design_id": solution.id}}, events)

        methodology: MethodologyData = service.generate_methodology(solution, ownership_context=ctx)
        serialized = methodology.model_dump(mode="json")

        _emit(
            writer,
            "tool_result",
            {"tool": "methodology_generation", "status": "completed", "version": methodology.version},
            events,
        )
        return {
            "methodology": serialized,
            "stage": "methodology_ready",
            "status": "completed",
            "events": events,
        }

    return methodology_generation_node


def create_research_lifecycle_graph(
    *,
    gap_verification_service: GapVerificationService,
    hypothesis_service: HypothesisService,
    solution_design_service: SolutionDesignService,
    methodology_service: MethodologyService,
    checkpointer: Any | None = None,
):
    """Compile the human-in-the-loop LangGraph workflow for Phase 1 lifecycle orchestration."""
    from langgraph.graph import END, START, StateGraph

    def _entry_router(state: ResearchLifecycleGraphState) -> str:
        if state.get("approved_solution") and state.get("solution_review_status") in {"approved", "edited"}:
            return "methodology_generation"
        if state.get("approved_hypothesis") and state.get("hypothesis_review_status") in {"approved", "edited"}:
            return "solution_design"
        if state.get("verification_report"):
            return "hypothesis_generation"
        return "gap_verification"

    def _after_hypothesis(state: ResearchLifecycleGraphState) -> str:
        if state.get("hypothesis_review_status") in {"approved", "edited"} and state.get("approved_hypothesis"):
            return "solution_design"
        return END

    def _after_solution(state: ResearchLifecycleGraphState) -> str:
        if state.get("solution_review_status") in {"approved", "edited"} and state.get("approved_solution"):
            return "methodology_generation"
        return END

    graph = StateGraph(ResearchLifecycleGraphState)
    graph.add_node("gap_verification", make_gap_verification_node(gap_verification_service))
    graph.add_node("hypothesis_generation", make_hypothesis_generation_node(hypothesis_service))
    graph.add_node("solution_design", make_solution_design_node(solution_design_service))
    graph.add_node("methodology_generation", make_methodology_generation_node(methodology_service))

    graph.add_conditional_edges(
        START,
        _entry_router,
        {
            "gap_verification": "gap_verification",
            "hypothesis_generation": "hypothesis_generation",
            "solution_design": "solution_design",
            "methodology_generation": "methodology_generation",
        },
    )
    graph.add_edge("gap_verification", "hypothesis_generation")
    graph.add_conditional_edges(
        "hypothesis_generation",
        _after_hypothesis,
        {"solution_design": "solution_design", END: END},
    )
    graph.add_conditional_edges(
        "solution_design",
        _after_solution,
        {"methodology_generation": "methodology_generation", END: END},
    )
    graph.add_edge("methodology_generation", END)

    return graph.compile(checkpointer=checkpointer)
