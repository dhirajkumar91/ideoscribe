"""Level 1 direct lightweight conversational LLM streaming service (no LangGraph)."""

from __future__ import annotations

import json
from typing import Any, Iterator

from research_core.config import PlatformSettings
from research_core.providers.llm.gemini import GeminiProvider
from research_core.providers.llm.gemini_with_backup import GeminiWithBackupProvider

from .context_loader import truncate_history
from .telemetry import ChatPerformanceTracker


_DIRECT_SYSTEM_INSTRUCTION = (
    "You are Ideoscribe, a clear, concise AI assistant. "
    "Answer directly without inventing citations, paper analyses, or experimental results."
)


def _build_direct_prompt(
    message: str,
    *,
    history: list[dict[str, str]] | None = None,
    context: dict[str, Any] | None = None,
    max_history: int = 8,
    char_budget: int = 12000,
) -> str:
    trimmed_history = truncate_history(history, max_messages=max_history, max_chars=char_budget)
    sections: list[str] = []
    if context:
        compact = {}
        if context.get("project_name"):
            compact["project_name"] = context["project_name"]
        if context.get("active_gap"):
            compact["active_gap"] = context["active_gap"]
        if context.get("selected_text"):
            compact["selected_text"] = str(context["selected_text"])[:4000]
        if compact:
            sections.append("Context: " + json.dumps(compact, ensure_ascii=False, default=str))
    if trimmed_history:
        history_lines = "\n".join(
            f"{item['role']}: {item['content']}"
            for item in trimmed_history
        )
        sections.append("History:\n" + history_lines)
    sections.append(message if not sections else "User: " + message)
    return "\n\n".join(sections)


def create_fast_chat_provider() -> GeminiProvider:
    """Create or reuse a pooled low-latency GeminiProvider for Level 1 chat."""
    llm = PlatformSettings.from_env().llm
    return GeminiWithBackupProvider(
        model=llm.effective_fast_chat_model,
        fallback_model=llm.effective_fast_chat_fallback_model,
        max_retries=llm.max_retries,
        request_interval=llm.fast_chat_min_request_interval,
        timeout_seconds=llm.timeout_seconds,
        max_output_tokens=llm.direct_chat_max_output_tokens,
        thinking_budget=llm.fast_chat_thinking_budget,
        system_instruction=_DIRECT_SYSTEM_INSTRUCTION,
        lane="fast_chat",
        max_concurrency=llm.fast_chat_max_concurrency,
        cb_failure_threshold=llm.provider_cb_failure_threshold,
        cb_cooldown_seconds=llm.provider_cb_cooldown_seconds,
        requires_tool_calling=False,
    )


class DirectChatService:
    """Streams direct LLM responses with zero tool schemas, LangGraph, or checkpointers."""

    def __init__(self, provider_factory: Any = None) -> None:
        self._provider_factory = provider_factory

    def stream(
        self,
        message: str,
        *,
        history: list[dict[str, str]] | None = None,
        context: dict[str, Any] | None = None,
        cancel_event: Any | None = None,
        tracker: ChatPerformanceTracker | None = None,
    ) -> Iterator[dict[str, Any]]:
        llm_cfg = PlatformSettings.from_env().llm
        prompt = _build_direct_prompt(
            message,
            history=history,
            context=context,
            max_history=llm_cfg.direct_chat_history_limit,
            char_budget=llm_cfg.direct_chat_history_char_budget,
        )
        factory = self._provider_factory or create_fast_chat_provider
        provider = factory()
        yield {
            "event": "agent_status",
            "data": {"status": "Thinking", "route": "direct_llm"},
        }

        if tracker is not None:
            tracker.mark("llm_request_started")
            tracker.llm_call_count += 1

        parts: list[str] = []
        status = "completed"
        received_first = False
        generate_stream = getattr(provider, "generate_stream", None)

        if callable(generate_stream):
            for chunk in generate_stream(prompt):
                if cancel_event is not None and cancel_event.is_set():
                    status = "cancelled"
                    break
                if not chunk:
                    continue
                if not received_first:
                    received_first = True
                    if tracker is not None:
                        tracker.mark("llm_first_token")
                parts.append(chunk)
                yield {"event": "message_delta", "data": {"content": chunk}}
        else:
            if cancel_event is not None and cancel_event.is_set():
                status = "cancelled"
            else:
                result = provider.generate(prompt)
                text = getattr(result, "text", "") or ""
                if text:
                    if tracker is not None:
                        tracker.mark("llm_first_token")
                    parts.append(text)
                    yield {"event": "message_delta", "data": {"content": text}}
                usage = getattr(result, "usage", None) or {}
                if tracker is not None and isinstance(usage, dict):
                    tracker.input_tokens += int(usage.get("input_tokens") or 0)
                    tracker.output_tokens += int(usage.get("output_tokens") or 0)

        if tracker is not None:
            tracker.mark("llm_completed")
            tracker.gemini_setup_ms = getattr(provider, "client_setup_ms", None)
            call_metrics = getattr(provider, "last_call_metrics", None)
            if isinstance(call_metrics, dict):
                tracker.input_tokens = max(tracker.input_tokens, int(call_metrics.get("input_tokens") or 0))
                tracker.output_tokens = max(tracker.output_tokens, int(call_metrics.get("output_tokens") or 0))

        yield {
            "event": "message_complete",
            "data": {"content": "".join(parts), "status": status, "route": "direct_llm"},
        }
