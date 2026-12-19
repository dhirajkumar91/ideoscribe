"""Reusable LangGraph nodes and conditional workflow for Interactive Gap Investigation.

Orchestrates GapInvestigationService, GapVerificationModesService, and
PostgresGapInvestigationRepository while enforcing researcher-approval gates
before persisted edits, splits, new related gaps, decisions, or finalization.
"""

from __future__ import annotations

import json
from typing import Any, Literal, TypedDict

from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.services.gap_investigation.service import GapInvestigationService


GapIntent = Literal[
    "question",
    "verify_llm",
    "verify_web",
    "verify_combined",
    "analyze_contradictions",
    "propose_edit",
    "propose_split",
    "propose_related_gap",
    "decision",
    "finalize",
    "handoff",
]


class GapInvestigationGraphState(TypedDict, total=False):
    owner_id: str
    project_id: str
    gap_id: str
    conversation_id: str | None
    user_message: str
    intent: str
    action_payload: dict[str, Any]
    gap_context: dict[str, Any]
    verification_result: dict[str, Any] | None
    proposal: dict[str, Any] | None
    decision_result: dict[str, Any] | None
    handoff_result: dict[str, Any] | None
    response: str
    status: Literal["running", "awaiting_researcher_approval", "completed", "rejected"]
    events: list[dict[str, Any]]


def _emit(writer: Any, event: str, data: dict[str, Any], events: list[dict[str, Any]]) -> None:
    payload = {"event": event, "data": data}
    events.append(payload)
    try:
        writer(payload)
    except Exception:  # noqa: BLE001
        pass


def build_gap_investigation_workflow(service: GapInvestigationService):
    """Build a compiled LangGraph workflow routing user gap-investigation intents."""
    from langgraph.config import get_stream_writer
    from langgraph.graph import END, START, StateGraph

    def load_gap_context(state: GapInvestigationGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        owner_id = str(state.get("owner_id") or "")
        gap_id = str(state.get("gap_id") or "")
        _emit(writer, "agent_status", {"status": "Loading gap context and investigation history..."}, events)
        detail = service.repo.get_gap_detail(owner_id, gap_id)
        authorize_resource_access(
            OwnershipContext(owner_id=owner_id, project_id=detail["project_id"], scope="project"),
            ResourceOwnershipRecord(
                resource_id=detail["id"],
                resource_type="project",
                owner_id=detail["owner_id"],
                project_id=detail["project_id"],
            ),
        )
        return {"gap_context": detail, "events": events, "status": "running"}

    def classify_user_intent(state: GapInvestigationGraphState) -> dict[str, Any]:
        explicit = str(state.get("intent") or "").strip()
        if explicit:
            return {"intent": explicit}
        text = str(state.get("user_message") or "").lower()
        if any(k in text for k in ("contradict", "counterexample", "already solved")):
            return {"intent": "analyze_contradictions"}
        if "verify" in text and "web" in text and ("llm" in text or "both" in text or "combined" in text):
            return {"intent": "verify_combined"}
        if "verify" in text and "web" in text:
            return {"intent": "verify_web"}
        if "verify" in text and ("llm" in text or "literature" in text):
            return {"intent": "verify_llm"}
        if "split" in text:
            return {"intent": "propose_split"}
        if any(k in text for k in ("edit", "narrow", "refine", "rewrite")):
            return {"intent": "propose_edit"}
        if any(k in text for k in ("related gap", "new gap")):
            return {"intent": "propose_related_gap"}
        if any(k in text for k in ("discard", "restore", "reopen")):
            return {"intent": "decision"}
        if any(k in text for k in ("finalize", "mark verified", "approve gap")):
            return {"intent": "finalize"}
        if any(k in text for k in ("proceed", "hypothesis", "develop")):
            return {"intent": "handoff"}
        return {"intent": "question"}

    def answer_gap_question(state: GapInvestigationGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        gap = state.get("gap_context") or {}
        question = str(state.get("user_message") or "")
        if service.provider is None:
            answer = (
                f"Active gap: {gap.get('title')} (status={gap.get('status')}, v{gap.get('current_version_number')}). "
                "Configure an LLM provider to synthesize detailed responses."
            )
        else:
            prompt = (
                "Answer the researcher's question about the active research gap strictly from the bounded gap context.\n"
                f"GAP CONTEXT:\n{json.dumps(gap, ensure_ascii=False, default=str)[:4500]}\n\n"
                f"QUESTION:\n{question}"
            )
            answer = service.provider.generate(prompt, temperature=0.2).text
        _emit(writer, "message_delta", {"content": answer}, events)
        return {"response": answer, "status": "completed", "events": events}

    def verify_gap_with_llm(state: GapInvestigationGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        _emit(writer, "tool_start", {"tool": "verify_gap", "arguments": {"mode": "llm"}}, events)
        res = service.run_verification(str(state["owner_id"]), str(state["gap_id"]), mode="llm")
        _emit(writer, "tool_result", {"tool": "verify_gap", "status": "completed"}, events)
        return {
            "verification_result": res,
            "response": res["verification_report"]["summary"],
            "status": "completed",
            "events": events,
        }

    def search_external_evidence(state: GapInvestigationGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        mode = "combined" if state.get("intent") == "verify_combined" else "web"
        payload = state.get("action_payload") or {}
        _emit(writer, "tool_start", {"tool": "verify_gap", "arguments": {"mode": mode}}, events)
        res = service.run_verification(
            str(state["owner_id"]),
            str(state["gap_id"]),
            mode=mode,
            search_queries=payload.get("search_queries"),
            focus_contradictions=bool(payload.get("focus_contradictions", True)),
        )
        _emit(writer, "tool_result", {"tool": "verify_gap", "status": "completed"}, events)
        return {
            "verification_result": res,
            "response": res["verification_report"]["summary"],
            "status": "completed",
            "events": events,
        }

    def analyze_contradictions(state: GapInvestigationGraphState) -> dict[str, Any]:
        return search_external_evidence({**state, "intent": "verify_combined", "action_payload": {**(state.get("action_payload") or {}), "focus_contradictions": True}})

    def prepare_gap_revision(state: GapInvestigationGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        payload = state.get("action_payload") or {}
        prop = service.propose_edit(
            str(state["owner_id"]),
            str(state["gap_id"]),
            proposed_title=payload.get("proposed_title"),
            proposed_description=payload.get("proposed_description"),
            rationale=str(payload.get("rationale") or ""),
            use_llm=bool(payload.get("use_llm", True)),
            instruction=str(state.get("user_message") or payload.get("instruction") or ""),
            conversation_id=state.get("conversation_id"),
        )
        _emit(writer, "agent_status", {"status": "Edit proposal ready for researcher approval."}, events)
        return {
            "proposal": prop,
            "response": f"Proposed revision awaits researcher approval (proposal {prop['id']}).",
            "status": "awaiting_researcher_approval",
            "events": events,
        }

    def prepare_gap_split(state: GapInvestigationGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        payload = state.get("action_payload") or {}
        prop = service.propose_split(
            str(state["owner_id"]),
            str(state["gap_id"]),
            children=payload.get("children"),
            rationale=str(payload.get("rationale") or ""),
            use_llm=bool(payload.get("use_llm", not payload.get("children"))),
            conversation_id=state.get("conversation_id"),
        )
        _emit(writer, "agent_status", {"status": "Split proposal ready for researcher approval."}, events)
        return {
            "proposal": prop,
            "response": f"Proposed gap split awaits researcher approval (proposal {prop['id']}).",
            "status": "awaiting_researcher_approval",
            "events": events,
        }

    def prepare_new_gap(state: GapInvestigationGraphState) -> dict[str, Any]:
        writer = get_stream_writer()
        events = list(state.get("events") or [])
        gap = state.get("gap_context") or {}
        payload = state.get("action_payload") or {}
        prop = service.propose_related_gap(
            str(state["owner_id"]),
            gap["project_id"],
            source_gap_id=str(state["gap_id"]),
            title=str(payload.get("title") or ""),
            description=str(payload.get("description") or ""),
            use_llm=bool(payload.get("use_llm", not payload.get("title"))),
            prompt_hint=str(state.get("user_message") or ""),
            conversation_id=state.get("conversation_id"),
        )
        _emit(writer, "agent_status", {"status": "Related gap proposal ready for researcher approval."}, events)
        return {
            "proposal": prop,
            "response": f"Related gap proposal awaits researcher approval (proposal {prop['id']}).",
            "status": "awaiting_researcher_approval",
            "events": events,
        }

    def prepare_gap_decision(state: GapInvestigationGraphState) -> dict[str, Any]:
        payload = state.get("action_payload") or {}
        decision = str(payload.get("decision") or "reopen")
        reason = str(payload.get("reason") or "")
        if not payload.get("confirmed"):
            return {
                "response": f"Action '{decision}' requires explicit researcher confirmation.",
                "status": "awaiting_researcher_approval",
            }
        if decision == "discard":
            res = service.repo.discard_gap(str(state["owner_id"]), str(state["gap_id"]), reason=reason)
        elif decision == "restore":
            res = service.repo.restore_gap(str(state["owner_id"]), str(state["gap_id"]), reason=reason)
        elif decision == "reopen":
            res = service.repo.reopen_gap(str(state["owner_id"]), str(state["gap_id"]), reason=reason)
        else:
            from research_core.exceptions import ResearchInputValidationError
            raise ResearchInputValidationError(f"Unsupported gap lifecycle decision '{decision}'. Allowed decisions: discard, restore, reopen.")
        return {"decision_result": res, "response": f"Decision '{decision}' recorded.", "status": "completed"}

    def finalize_gap_node(state: GapInvestigationGraphState) -> dict[str, Any]:
        payload = state.get("action_payload") or {}
        if not payload.get("confirmed"):
            return {
                "response": "Approving a gap as verified requires explicit researcher review and confirmation.",
                "status": "awaiting_researcher_approval",
            }
        res = service.repo.finalize_gap(
            str(state["owner_id"]),
            str(state["gap_id"]),
            final_notes=str(payload.get("final_notes") or ""),
            confirmed=True,
        )
        return {
            "decision_result": res,
            "response": "Research gap verified and locked as an immutable snapshot. You can now begin developing hypotheses and solutions.",
            "status": "completed",
        }

    def handoff_to_research_lifecycle(state: GapInvestigationGraphState) -> dict[str, Any]:
        payload = state.get("action_payload") or {}
        res = service.proceed_to_hypothesis_development(
            str(state["owner_id"]),
            str(state["gap_id"]),
            count=int(payload.get("count") or 2),
            use_llm=bool(payload.get("use_llm", True)),
            manual_hypothesis=payload.get("manual_hypothesis"),
        )
        return {
            "handoff_result": res,
            "response": f"Development initialized with {len(res['hypotheses'])} hypothesis candidate(s).",
            "status": "completed",
        }

    graph = StateGraph(GapInvestigationGraphState)
    graph.add_node("load_gap_context", load_gap_context)
    graph.add_node("classify_user_intent", classify_user_intent)
    graph.add_node("answer_gap_question", answer_gap_question)
    graph.add_node("verify_gap_with_llm", verify_gap_with_llm)
    graph.add_node("search_external_evidence", search_external_evidence)
    graph.add_node("analyze_contradictions", analyze_contradictions)
    graph.add_node("prepare_gap_revision", prepare_gap_revision)
    graph.add_node("prepare_gap_split", prepare_gap_split)
    graph.add_node("prepare_new_gap", prepare_new_gap)
    graph.add_node("prepare_gap_decision", prepare_gap_decision)
    graph.add_node("finalize_gap", finalize_gap_node)
    graph.add_node("handoff_to_research_lifecycle", handoff_to_research_lifecycle)

    graph.add_edge(START, "load_gap_context")
    graph.add_edge("load_gap_context", "classify_user_intent")

    graph.add_conditional_edges(
        "classify_user_intent",
        lambda st: st.get("intent") or "question",
        {
            "question": "answer_gap_question",
            "verify_llm": "verify_gap_with_llm",
            "verify_web": "search_external_evidence",
            "verify_combined": "search_external_evidence",
            "analyze_contradictions": "analyze_contradictions",
            "propose_edit": "prepare_gap_revision",
            "propose_split": "prepare_gap_split",
            "propose_related_gap": "prepare_new_gap",
            "decision": "prepare_gap_decision",
            "finalize": "finalize_gap",
            "handoff": "handoff_to_research_lifecycle",
        },
    )

    for terminal in (
        "answer_gap_question",
        "verify_gap_with_llm",
        "search_external_evidence",
        "analyze_contradictions",
        "prepare_gap_revision",
        "prepare_gap_split",
        "prepare_new_gap",
        "prepare_gap_decision",
        "finalize_gap",
        "handoff_to_research_lifecycle",
    ):
        graph.add_edge(terminal, END)

    return graph.compile()
