"""Deterministic-first intent routing for Master Supervisor without unnecessary LLM calls."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

OrchestrationIntent = Literal[
    "paper_analysis",
    "research_gap_analysis",
    "cross_paper_analysis",
    "development_workspace",
    "research_assisted_chat",
    "architecture_design",
    "code_generation",
    "experiment_execution",
    "experiment_evaluation",
    "manuscript_assistance",
]

_INTENT_RULES: list[tuple[OrchestrationIntent, re.Pattern[str]]] = [
    ("cross_paper_analysis", re.compile(r"\b(compare|cross[- ]?paper|comparison)\b", re.IGNORECASE)),
    ("research_gap_analysis", re.compile(r"\b((?:discover|identify|find|extract)\s+(?:research\s+)?gaps?|gap\s+analysis)\b", re.IGNORECASE)),
    ("paper_analysis", re.compile(r"\b(analy[sz]e\s+(?:this\s+|these\s+)?paper|paper\s+analysis|summarize\s+paper|batch)\b", re.IGNORECASE)),
    ("experiment_execution", re.compile(r"\b(run\s+(?:this\s+)?experiment|execute\s+(?:code|training)|sandbox)\b", re.IGNORECASE)),
    ("experiment_evaluation", re.compile(r"\b(evaluat\w+|ablation|statistical\s+test|robustness|optimi[sz]e)\b", re.IGNORECASE)),
    ("code_generation", re.compile(r"\b(generate\s+code|code\s+workspace|implement\s+model)\b", re.IGNORECASE)),
    ("architecture_design", re.compile(r"\b(architecture|model\s+design|generate\s+architectures?)\b", re.IGNORECASE)),
    ("development_workspace", re.compile(r"\b(hypothesis|solution\s+design|methodology|develop\s+this|co-?pilot)\b", re.IGNORECASE)),
    ("manuscript_assistance", re.compile(r"\b(manuscript|draft\s+paper|scientific\s+writing|outline)\b", re.IGNORECASE)),
    ("research_gap_analysis", re.compile(r"\bresearch\s+gaps?\b", re.IGNORECASE)),
]

RESEARCH_INTENTS = {"paper_analysis", "research_gap_analysis", "cross_paper_analysis", "research_assisted_chat"}
DEVELOPMENT_INTENTS = {
    "development_workspace",
    "architecture_design",
    "code_generation",
    "experiment_execution",
    "experiment_evaluation",
    "manuscript_assistance",
}


@dataclass(frozen=True)
class MasterRoutePlan:
    intent: OrchestrationIntent
    supervisor: Literal["research_supervisor", "development_supervisor", "hybrid"]
    agents: list[str]
    execution_plan: list[dict[str, Any]]
    deterministic: bool = True
    reason: str = ""


def route_master_intent(
    *,
    requested_intent: str | None = None,
    query: str = "",
    has_papers: bool = False,
    has_context_package: bool = False,
) -> MasterRoutePlan:
    clean_req = (requested_intent or "").strip().lower()
    resolved_intent: OrchestrationIntent | None = None

    valid_intents = RESEARCH_INTENTS | DEVELOPMENT_INTENTS
    if clean_req in valid_intents:
        resolved_intent = clean_req  # type: ignore[assignment]
        reason = "explicit_intent"
    else:
        for intent_name, pat in _INTENT_RULES:
            if pat.search(query or ""):
                resolved_intent = intent_name
                reason = f"keyword_rule:{intent_name}"
                break

    if resolved_intent is None:
        if has_papers and has_context_package:
            resolved_intent = "research_gap_analysis"
            reason = "input_shape_research_gap"
        elif has_papers:
            resolved_intent = "paper_analysis"
            reason = "input_shape_papers"
        elif has_context_package:
            resolved_intent = "development_workspace"
            reason = "input_shape_context_package"
        else:
            resolved_intent = "research_assisted_chat"
            reason = "default_research_chat"

    if resolved_intent == "paper_analysis":
        return MasterRoutePlan(
            intent=resolved_intent,
            supervisor="research_supervisor",
            agents=["paper_analyst"],
            execution_plan=[{"step": "paper_analyst", "supervisor": "research_supervisor"}],
            deterministic=True,
            reason=reason,
        )
    if resolved_intent == "cross_paper_analysis":
        return MasterRoutePlan(
            intent=resolved_intent,
            supervisor="research_supervisor",
            agents=["paper_analyst", "cross_paper_analyst", "evidence_reviewer"],
            execution_plan=[
                {"step": "paper_analyst", "supervisor": "research_supervisor"},
                {"step": "cross_paper_analyst", "supervisor": "research_supervisor"},
                {"step": "evidence_reviewer", "supervisor": "research_supervisor"},
            ],
            deterministic=True,
            reason=reason,
        )
    if resolved_intent == "research_gap_analysis":
        agents = ["paper_analyst", "gap_researcher", "web_researcher", "evidence_reviewer"]
        if has_context_package or "develop" in (query or "").lower():
            return MasterRoutePlan(
                intent=resolved_intent,
                supervisor="hybrid",
                agents=agents + ["development_planner"],
                execution_plan=[
                    {"step": "research_supervisor", "agents": agents},
                    {"step": "development_supervisor", "agents": ["development_planner"]},
                ],
                deterministic=True,
                reason=f"{reason}+handoff",
            )
        return MasterRoutePlan(
            intent=resolved_intent,
            supervisor="research_supervisor",
            agents=agents,
            execution_plan=[{"step": s, "supervisor": "research_supervisor"} for s in agents],
            deterministic=True,
            reason=reason,
        )
    if resolved_intent == "research_assisted_chat":
        return MasterRoutePlan(
            intent=resolved_intent,
            supervisor="research_supervisor",
            agents=["web_researcher", "evidence_reviewer"],
            execution_plan=[
                {"step": "web_researcher", "supervisor": "research_supervisor"},
                {"step": "evidence_reviewer", "supervisor": "research_supervisor"},
            ],
            deterministic=True,
            reason=reason,
        )

    # Development domain intents
    dev_agent_map = {
        "development_workspace": ["development_planner"],
        "architecture_design": ["development_planner", "architecture_agent"],
        "code_generation": ["development_planner", "architecture_agent", "coding_agent"],
        "experiment_execution": ["development_planner", "experiment_agent"],
        "experiment_evaluation": ["development_planner", "experiment_agent"],
        "manuscript_assistance": ["development_planner"],
    }
    dev_agents = dev_agent_map.get(resolved_intent, ["development_planner"])
    return MasterRoutePlan(
        intent=resolved_intent,
        supervisor="development_supervisor",
        agents=dev_agents,
        execution_plan=[{"step": a, "supervisor": "development_supervisor"} for a in dev_agents],
        deterministic=True,
        reason=reason,
    )
