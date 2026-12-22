"""Intent pre-router separating Instant, Direct LLM, Research Agent, and Execution routes."""

from __future__ import annotations

import logging
import re
from enum import Enum
from typing import Any, Callable

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

_PUNCTUATION_RE = re.compile(r"[!?.。,，;:\"'`~]+$")
_SPACE_RE = re.compile(r"\s+")

_INSTANT_GREETING_PHRASES = frozenset(
    {
        "hello",
        "hi",
        "hey",
        "hi there",
        "hello there",
        "hey there",
        "good morning",
        "good afternoon",
        "good evening",
        "greetings",
        "howdy",
        "yo",
    }
)

_INSTANT_ACK_PHRASES = frozenset(
    {
        "thanks",
        "thank you",
        "thanks a lot",
        "thank you very much",
        "thx",
        "ty",
        "ok thanks",
        "okay thanks",
        "got it thanks",
        "cool thanks",
        "great thanks",
        "sounds good thanks",
    }
)

_EXPLICIT_EXECUTION_UI_ACTIONS = frozenset(
    {
        "run_experiment",
        "submit_execution",
        "retry_execution",
        "start_training",
        "run_sandbox",
        "cancel_execution",
        "evaluate_execution",
    }
)

_EXPLICIT_RESEARCH_UI_ACTIONS = frozenset(
    {
        "compare_papers",
        "analyze_paper",
        "discover_gaps",
        "verify_gap",
        "propose_hypotheses",
        "design_methodology",
        "design_architecture",
        "generate_code",
        "generate_manuscript",
        "investigate_gap",
        "upload_paper",
    }
)

_EXECUTION_PATTERNS = (
    re.compile(r"\b(run|start|launch|execute|submit|trigger|retry|restart)\b.*\b(experiment|training|sandbox|job|code project|eval(?:uation)? run)\b", re.IGNORECASE),
    re.compile(r"\b(training experiment|execution job|sandbox execution)\b", re.IGNORECASE),
)

_RESEARCH_PATTERNS = (
    re.compile(r"\b(analy[sz]e|inspect|review|examine|read)\b.*\b(paper|papers|pdf|pdfs|document|documents|manuscript)\b", re.IGNORECASE),
    re.compile(r"\b(compare|cross[- ]paper|contrast|synthesize)\b.*\b(paper|papers|uploaded|studies|documents)\b", re.IGNORECASE),
    re.compile(r"\b(discover|find|identify|extract|explain|verify|validate|refine|split|finalize|prioritize)\b.*\b(gap|gaps|research gap|research gaps)\b", re.IGNORECASE),
    re.compile(r"\b(this|the|my|our|selected|active)\s+(research\s+)?gap\b", re.IGNORECASE),
    re.compile(r"\b(uploaded|project|selected)\s+(paper|papers|pdf|pdfs|document|documents|dataset|gap|gaps)\b", re.IGNORECASE),
    re.compile(r"\b(hypothesis|hypotheses|solution design|methodology|ablation study|model architecture|custom model)\b", re.IGNORECASE),
    re.compile(r"\b(generate|build|design|draft|write)\b.*\b(methodology|architecture|research code|manuscript|latex|citation|abstract|section|hypothesis|hypotheses)\b", re.IGNORECASE),
    re.compile(r"\b(verify|check|fact[- ]check|search literature|search\s+(?:arxiv|pubmed|scholar)|literature search|recent papers|current papers)\b", re.IGNORECASE),
    re.compile(r"\b(statistical test|p-value|confidence interval|error analysis|robustness|reproducibility manifest)\b", re.IGNORECASE),
    re.compile(r"\b(save note|research note|my project|in my project|for this project)\b", re.IGNORECASE),
    re.compile(r"\b(development\s+workspace|context\s+package|verified\s+gap|develop\s+(?:a|the|this)\s+(?:idea|hypothesis|solution|methodology|model))\b", re.IGNORECASE),
)

_WEB_SEARCH_PATTERNS = (
    re.compile(r"^\s*search\b", re.IGNORECASE),
    re.compile(r"\b(search\s+(?:the\s+web|online|for|arxiv|scholar|pubmed|papers?)|web search|look up online|find online|latest|recent|2025|2026|current news|today|state of the art|sota)\b", re.IGNORECASE),
)

_DIRECT_CONCEPT_PREFIX_RE = re.compile(
    r"^\s*(what is|what are|define|explain|describe|summarize this|summarize the selected paragraph|paraphrase|rewrite|how does|why does|difference between)\b",
    re.IGNORECASE,
)


class ChatRoute(str, Enum):
    """Execution routes ordered from lowest to highest orchestration weight."""

    INSTANT = "instant"
    DIRECT_LLM = "direct_llm"
    RESEARCH = "research"
    EXECUTION = "execution"


class ChatRoutingContext(BaseModel):
    """Minimal caller/UI context evaluated during route selection."""

    scope: str = "general"
    web_search_enabled: bool = False
    has_project: bool = False
    paper_count: int = 0
    selected_paper_count: int = 0
    has_active_gap: bool = False
    active_gap_status: str = ""
    ui_action: str | None = None
    selected_experiment_id: str | None = None
    selected_code_project_id: str | None = None


class RoutingDecision(BaseModel):
    """Audit record explaining which route was chosen and why."""

    route: ChatRoute
    reason: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    requires_project_context: bool = False
    requires_tools: bool = False
    lightweight_classifier_used: bool = False
    ui_action: str | None = None


def _normalize_for_exact_match(text: str) -> str:
    cleaned = _SPACE_RE.sub(" ", text.strip().lower())
    return _PUNCTUATION_RE.sub("", cleaned).strip()


def _extract_message(request_or_message: Any) -> str:
    if isinstance(request_or_message, str):
        return request_or_message
    msg = getattr(request_or_message, "message", None)
    if isinstance(msg, str):
        return msg
    if isinstance(request_or_message, dict):
        return str(request_or_message.get("message") or "")
    return str(request_or_message or "")


class ChatIntentRouter:
    """Fast, deterministic-first chat router with optional lightweight tie-breaker."""

    def classify_sync(
        self,
        request_or_message: Any,
        context: ChatRoutingContext | dict[str, Any] | None = None,
        *,
        llm_classifier: Callable[[str], str] | None = None,
    ) -> RoutingDecision:
        message = _extract_message(request_or_message).strip()
        if isinstance(context, ChatRoutingContext):
            ctx = context
        elif isinstance(context, dict):
            ctx = ChatRoutingContext(**context)
        else:
            ctx = ChatRoutingContext()

        action = (ctx.ui_action or "").strip().lower() or None

        # 1. Explicit UI action always overrides ambiguous text.
        if action in _EXPLICIT_EXECUTION_UI_ACTIONS:
            decision = RoutingDecision(
                route=ChatRoute.EXECUTION,
                reason=f"explicit_ui_action:{action}",
                requires_project_context=True,
                requires_tools=False,
                ui_action=action,
            )
            logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
            return decision

        if action in _EXPLICIT_RESEARCH_UI_ACTIONS:
            decision = RoutingDecision(
                route=ChatRoute.RESEARCH,
                reason=f"explicit_ui_action:{action}",
                requires_project_context=True,
                requires_tools=True,
                ui_action=action,
            )
            logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
            return decision

        if action == "general_chat":
            decision = RoutingDecision(
                route=ChatRoute.DIRECT_LLM,
                reason="explicit_ui_action:general_chat",
                requires_project_context=False,
                requires_tools=False,
                ui_action=action,
            )
            logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
            return decision

        # 2. Conservative exact-match deterministic fast responses (Level 0).
        normalized = _normalize_for_exact_match(message)
        if normalized in _INSTANT_GREETING_PHRASES:
            decision = RoutingDecision(
                route=ChatRoute.INSTANT,
                reason="exact_greeting_match",
                requires_project_context=False,
                requires_tools=False,
            )
            logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
            return decision

        if normalized in _INSTANT_ACK_PHRASES:
            decision = RoutingDecision(
                route=ChatRoute.INSTANT,
                reason="exact_acknowledgement_match",
                requires_project_context=False,
                requires_tools=False,
            )
            logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
            return decision

        # 3. Direct execution requests (Phase 6/7 sandbox & experiment runner).
        # Conceptual "what is / explain ..." questions remain normal chat unless requesting execution.
        is_conceptual_question = bool(_DIRECT_CONCEPT_PREFIX_RE.match(message)) and not any(
            tok in message.lower() for tok in ("research gap", "this gap", "uploaded paper", "my project")
        )
        if not is_conceptual_question and any(pattern.search(message) for pattern in _EXECUTION_PATTERNS):
            decision = RoutingDecision(
                route=ChatRoute.EXECUTION,
                reason="execution_workflow_intent",
                confidence=0.92,
                requires_project_context=True,
                requires_tools=False,
            )
            logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
            return decision

        # 4. Research operations requiring LangGraph, tools, papers, gaps, or live search.
        if any(pattern.search(message) for pattern in _RESEARCH_PATTERNS):
            decision = RoutingDecision(
                route=ChatRoute.RESEARCH,
                reason="research_workflow_intent",
                confidence=0.92,
                requires_project_context=True,
                requires_tools=True,
            )
            logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
            return decision

        if ctx.web_search_enabled and any(pattern.search(message) for pattern in _WEB_SEARCH_PATTERNS):
            decision = RoutingDecision(
                route=ChatRoute.RESEARCH,
                reason="live_web_search_intent",
                confidence=0.9,
                requires_project_context=(ctx.scope != "general"),
                requires_tools=True,
            )
            logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
            return decision

        # When actively investigating a selected gap and asking context-dependent follow-ups
        if ctx.has_active_gap and any(
            phrase in message.lower()
            for phrase in ("alternative explanation", "confounding", "evidence", "supporting", "contradicting", "verify")
        ):
            decision = RoutingDecision(
                route=ChatRoute.RESEARCH,
                reason="active_gap_investigation_followup",
                confidence=0.88,
                requires_project_context=True,
                requires_tools=True,
            )
            logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
            return decision

        # 5. Selected-paper scope asking about selected papers without using "uploaded" phrasing
        if ctx.scope == "selected" and ctx.selected_paper_count > 0 and any(
            phrase in message.lower() for phrase in ("these papers", "selected papers", "this paper", "the paper")
        ):
            decision = RoutingDecision(
                route=ChatRoute.RESEARCH,
                reason="selected_papers_reference",
                confidence=0.9,
                requires_project_context=True,
                requires_tools=True,
            )
            logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
            return decision

        # 6. Inline paragraph summary or conceptual Q&A goes directly to fast LLM.
        if is_conceptual_question or len(message.split()) <= 18:
            decision = RoutingDecision(
                route=ChatRoute.DIRECT_LLM,
                reason="direct_conversational_or_conceptual_query",
                confidence=0.9,
                requires_project_context=ctx.has_active_gap,
                requires_tools=False,
            )
            logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
            return decision

        # 7. Optional lightweight classifier ONLY when explicitly provided for longer ambiguous prompts.
        if llm_classifier is not None:
            try:
                label = str(llm_classifier(message) or "").strip().upper()
                if "EXECUTION" in label:
                    decision = RoutingDecision(
                        route=ChatRoute.EXECUTION,
                        reason="lightweight_classifier_execution",
                        confidence=0.75,
                        requires_project_context=True,
                        requires_tools=False,
                        lightweight_classifier_used=True,
                    )
                    logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
                    return decision
                if "RESEARCH" in label:
                    decision = RoutingDecision(
                        route=ChatRoute.RESEARCH,
                        reason="lightweight_classifier_research",
                        confidence=0.75,
                        requires_project_context=(ctx.scope != "general"),
                        requires_tools=True,
                        lightweight_classifier_used=True,
                    )
                    logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
                    return decision
            except Exception:  # noqa: BLE001 - safe fallback to direct chat
                logger.warning("Lightweight intent classifier failed; falling back to direct_llm")

        decision = RoutingDecision(
            route=ChatRoute.DIRECT_LLM,
            reason="default_conversational_fallback",
            confidence=0.8,
            requires_project_context=ctx.has_active_gap,
            requires_tools=False,
        )
        logger.info("chat_route_selected route=%s reason=%s", decision.route.value, decision.reason)
        return decision

    async def classify(
        self,
        request: Any,
        context: ChatRoutingContext | dict[str, Any] | None = None,
        *,
        llm_classifier: Callable[[str], str] | None = None,
    ) -> RoutingDecision:
        return self.classify_sync(request, context, llm_classifier=llm_classifier)
