"""Intent classification and quick-action routing for the AI Research Co-pilot."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CopilotRouteDecision:
    intent: str  # "direct_discussion" | "research_assisted" | "revision_request"
    needs_web_search: bool
    search_focus: str  # "supporting" | "contradicting" | "general" | "methods" | "metrics"
    action_key: str | None = None
    reason: str = ""


QUICK_ACTIONS: dict[str, dict[str, Any]] = {
    # Shared
    "critique": {
        "label": "Critique Candidate",
        "intent": "direct_discussion",
        "needs_web_search": False,
        "focus": "general",
        "prompt": "Provide a rigorous critical review of this candidate's scientific logic, weakest assumptions, and potential flaws.",
    },
    "supporting_research": {
        "label": "Find Supporting Research",
        "intent": "research_assisted",
        "needs_web_search": True,
        "focus": "supporting",
        "prompt": "Search scholarly literature and external sources for empirical or theoretical evidence supporting this candidate.",
    },
    "contradictory_evidence": {
        "label": "Find Contradictory Evidence",
        "intent": "research_assisted",
        "needs_web_search": True,
        "focus": "contradicting",
        "prompt": "Search literature and external sources for findings that contradict, limit, or already solve parts of this candidate.",
    },
    "evaluate_feasibility": {
        "label": "Evaluate Feasibility",
        "intent": "research_assisted",
        "needs_web_search": True,
        "focus": "methods",
        "prompt": "Evaluate practical, computational, data, and experimental feasibility given real-world benchmarks and constraints.",
    },
    "propose_revision": {
        "label": "Generate Revised Version",
        "intent": "revision_request",
        "needs_web_search": False,
        "focus": "general",
        "prompt": "Generate an improved, structured revision proposal addressing the weaknesses and discussion points raised so far.",
    },
    # Stage 1 Hypothesis
    "check_falsifiability": {
        "label": "Check Falsifiability",
        "intent": "direct_discussion",
        "needs_web_search": False,
        "focus": "general",
        "prompt": "Evaluate whether this hypothesis makes sharp falsifiable predictions and propose a concrete experiment that could refute it.",
    },
    "missing_variables": {
        "label": "Identify Missing Variables",
        "intent": "direct_discussion",
        "needs_web_search": False,
        "focus": "general",
        "prompt": "Identify missing independent, dependent, confounding, or control variables and unclear assumptions.",
    },
    "alternative_explanations": {
        "label": "Alternative Explanations",
        "intent": "research_assisted",
        "needs_web_search": True,
        "focus": "contradicting",
        "prompt": "Search literature for alternative hypotheses or competing mechanisms that could explain the observed phenomenon.",
    },
    "stronger_predictions": {
        "label": "Suggest Stronger Predictions",
        "intent": "revision_request",
        "needs_web_search": False,
        "focus": "general",
        "prompt": "Propose a revised version with sharper quantitative predictions, clear measurable variables, and tighter falsifiability criteria.",
    },
    # Stage 2 Solution
    "similar_methods": {
        "label": "Find Similar Methods",
        "intent": "research_assisted",
        "needs_web_search": True,
        "focus": "methods",
        "prompt": "Search recent papers and implementations for similar architectures or methods and compare how they differ.",
    },
    "compare_architectures": {
        "label": "Compare Alternatives",
        "intent": "research_assisted",
        "needs_web_search": True,
        "focus": "methods",
        "prompt": "Compare alternative architectural strategies against this solution, noting trade-offs and custom vs. hybrid choices.",
    },
    "examine_novelty": {
        "label": "Examine Novelty",
        "intent": "research_assisted",
        "needs_web_search": True,
        "focus": "contradicting",
        "prompt": "Search literature to check novelty risks and verify whether existing published methods already implement this solution.",
    },
    "missing_components": {
        "label": "Missing Components",
        "intent": "direct_discussion",
        "needs_web_search": False,
        "focus": "general",
        "prompt": "Analyze architectural component boundaries, missing conditioning/normalization layers, and integration risks.",
    },
    # Stage 3 Methodology
    "similar_protocols": {
        "label": "Similar Experimental Protocols",
        "intent": "research_assisted",
        "needs_web_search": True,
        "focus": "methods",
        "prompt": "Search published experimental protocols in this domain and compare splitting, preprocessing, and training setup.",
    },
    "verify_metrics": {
        "label": "Verify Evaluation Metrics",
        "intent": "research_assisted",
        "needs_web_search": True,
        "focus": "metrics",
        "prompt": "Verify whether the configured evaluation metrics match domain standards and avoid misleading task evaluation.",
    },
    "recommend_baselines": {
        "label": "Recommend Baselines",
        "intent": "research_assisted",
        "needs_web_search": True,
        "focus": "methods",
        "prompt": "Recommend strong, reproducible baseline methods grounded in published literature for fair comparison.",
    },
    "leakage_risks": {
        "label": "Examine Data Leakage Risks",
        "intent": "direct_discussion",
        "needs_web_search": False,
        "focus": "general",
        "prompt": "Audit preprocessing and train/validation/test splitting for group, speaker, temporal, or normalization leakage risks.",
    },
    "review_statistics": {
        "label": "Review Statistical Methods",
        "intent": "direct_discussion",
        "needs_web_search": False,
        "focus": "general",
        "prompt": "Critique statistical significance testing, sample size assumptions, repeated seeds, and confidence interval rigor.",
    },
    "suggest_ablations": {
        "label": "Suggest Ablation Studies",
        "intent": "direct_discussion",
        "needs_web_search": False,
        "focus": "general",
        "prompt": "Recommend targeted ablation studies isolating each architectural or methodological claim.",
    },
}

_REVISION_RE = re.compile(
    r"\b(revis\w+|rewrite|improve\s+this|generate\s+(?:a\s+)?revised|propose\s+(?:a\s+)?(?:change|revision|update)|"
    r"refine\s+(?:this|the)|add\s+(?:missing\s+)?variables|tighten\s+(?:this|the)|update\s+(?:the\s+)?(?:hypothesis|solution|methodology))\b",
    re.IGNORECASE,
)

_RESEARCH_RE = re.compile(
    r"\b(search|find\s+(?:papers?|literature|evidence|studies|datasets?|benchmarks?|similar|supporting|contradict)|"
    r"verify\b|evidence\b|contradict\w*|novelty|already\s+(?:solved|published)|recent\s+(?:work|research|papers?)|"
    r"baseline|benchmark|feasibil\w+|citation|doi|literature|arxiv|semantic\s+scholar|official\s+doc)\b",
    re.IGNORECASE,
)

_CONTRADICT_RE = re.compile(r"\b(contradict\w*|refut\w*|already\s+solved|counter[- ]?evidence|weakness\w*)\b", re.IGNORECASE)


STAGE_QUICK_ACTION_KEYS: dict[str, list[str]] = {
    "hypothesis": [
        "critique",
        "check_falsifiability",
        "missing_variables",
        "supporting_research",
        "contradictory_evidence",
        "alternative_explanations",
        "stronger_predictions",
        "propose_revision",
    ],
    "solution_design": [
        "critique",
        "similar_methods",
        "compare_architectures",
        "examine_novelty",
        "missing_components",
        "evaluate_feasibility",
        "contradictory_evidence",
        "propose_revision",
    ],
    "methodology": [
        "critique",
        "similar_protocols",
        "verify_metrics",
        "recommend_baselines",
        "leakage_risks",
        "review_statistics",
        "suggest_ablations",
        "propose_revision",
    ],
}


def quick_actions_for_artifact(artifact_type: str) -> list[dict[str, Any]]:
    keys = STAGE_QUICK_ACTION_KEYS.get(
        artifact_type,
        ["critique", "supporting_research", "contradictory_evidence", "propose_revision"],
    )
    items: list[dict[str, Any]] = []
    for k in keys:
        spec = QUICK_ACTIONS.get(k)
        if spec:
            items.append(
                {
                    "key": k,
                    "label": spec["label"],
                    "intent": spec["intent"],
                    "needs_web_search": bool(spec["needs_web_search"]),
                    "prompt": spec["prompt"],
                }
            )
    return items


class CopilotIntentRouter:
    """Routes researcher messages cleanly across direct LLM, hybrid research, and revision engine."""

    @staticmethod
    def classify(
        message: str,
        *,
        artifact_type: str | None = None,
        action_key: str | None = None,
        web_search_enabled: bool | None = None,
        enable_web_search: bool | None = None,
        force_revision: bool = False,
        generate_revision: bool | None = None,
    ) -> CopilotRouteDecision:
        _ = artifact_type
        web_flag = enable_web_search if web_search_enabled is None else web_search_enabled
        rev_flag = bool(force_revision or generate_revision)
        if action_key and action_key in QUICK_ACTIONS:
            spec = QUICK_ACTIONS[action_key]
            needs_search = bool(spec["needs_web_search"])
            if web_flag is False:
                needs_search = False
            elif web_flag is True:
                needs_search = True
            return CopilotRouteDecision(
                intent="revision_request" if rev_flag else spec["intent"],
                needs_web_search=needs_search,
                search_focus=spec["focus"],
                action_key=action_key,
                reason=f"quick_action:{action_key}",
            )

        text = (message or "").strip()
        is_revision = rev_flag or bool(_REVISION_RE.search(text))
        wants_search = bool(_RESEARCH_RE.search(text))
        focus = "contradicting" if _CONTRADICT_RE.search(text) else "general"

        if is_revision:
            needs_search = bool(web_flag) if web_flag is not None else wants_search
            return CopilotRouteDecision(
                intent="revision_request",
                needs_web_search=needs_search,
                search_focus=focus,
                action_key=action_key,
                reason="detected_revision_intent",
            )

        if web_flag is True or wants_search:
            needs_search = web_flag is not False
            return CopilotRouteDecision(
                intent="research_assisted" if needs_search else "direct_discussion",
                needs_web_search=needs_search,
                search_focus=focus,
                action_key=action_key,
                reason="detected_research_intent",
            )

        return CopilotRouteDecision(
            intent="direct_discussion",
            needs_web_search=False,
            search_focus="general",
            action_key=action_key,
            reason="direct_candidate_discussion",
        )
