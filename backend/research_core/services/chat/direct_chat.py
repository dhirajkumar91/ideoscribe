"""Level 1 direct lightweight conversational LLM streaming via RoleBasedModelRouter."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Iterator

from research_core.config import PlatformSettings
from research_core.exceptions import ProviderConfigurationError
from research_core.providers.llm.errors import ClassifiedProviderError
from research_core.providers.llm.model_router import ModelSelection, RoleBasedModelRouter
from research_core.providers.llm.registry import get_provider_registry

from .context_loader import truncate_history
from .telemetry import ChatPerformanceTracker

logger = logging.getLogger(__name__)

_DIRECT_SYSTEM_INSTRUCTION = (
    "You are Ideoscribe, a clear, concise AI assistant. "
    "Answer directly without inventing citations, paper analyses, or experimental results."
)

_NON_RETRYABLE_DIRECT = {"authentication_failed", "invalid_request"}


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
        history_lines = "\n".join(f"{item['role']}: {item['content']}" for item in trimmed_history)
        sections.append("History:\n" + history_lines)
    sections.append(message if not sections else "User: " + message)
    return "\n\n".join(sections)


def select_fast_chat_candidates(
    *,
    estimated_input_tokens: int = 0,
    role: str = "master_supervisor",
) -> list[ModelSelection]:
    """Resolve ordered free-tier streaming candidates through RoleBasedModelRouter."""
    settings = PlatformSettings.from_env()
    router = RoleBasedModelRouter(get_provider_registry())
    return router.candidate_selections(
        role=role,
        task_complexity="standard",
        requires_structured_output=False,
        requires_tool_calling=False,
        requires_streaming=True,
        estimated_input_tokens=estimated_input_tokens,
        output_reserve_tokens=settings.llm.direct_chat_max_output_tokens,
        system_instruction=_DIRECT_SYSTEM_INSTRUCTION,
    )


def create_fast_chat_provider():
    """Select the primary RoleBasedModelRouter provider for Level 1 chat (never hardcodes Gemini)."""
    return select_fast_chat_candidates()[0].provider


class DirectChatService:
    """Streams direct LLM responses routed via Master Supervisor / RoleBasedModelRouter."""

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

        candidates: list[ModelSelection | Any]
        if self._provider_factory is not None:
            candidates = [self._provider_factory()]
            routing_mode = "custom_provider_factory"
        elif create_fast_chat_provider.__module__ != __name__ or (
            globals().get("create_fast_chat_provider") is not _ORIGINAL_CREATE_FAST_CHAT_PROVIDER
        ):
            # Honor test monkeypatches cleanly
            candidates = [create_fast_chat_provider()]
            routing_mode = "overridden_provider_factory"
        else:
            est_tokens = max(64, len(prompt) // 4)
            candidates = select_fast_chat_candidates(estimated_input_tokens=est_tokens)
            routing_mode = "role_based_model_router"

        parts: list[str] = []
        status = "completed"
        fallback_attempts = 0
        used_provider_name = ""
        used_model_name = ""
        selection_reason = routing_mode
        last_exc: Exception | None = None
        provider_obj: Any = None
        provider_t0 = time.perf_counter()

        for attempt_idx, cand in enumerate(candidates):
            if cancel_event is not None and cancel_event.is_set():
                status = "cancelled"
                break

            if isinstance(cand, ModelSelection):
                provider_obj = cand.provider
                used_provider_name = cand.provider_name
                used_model_name = cand.model
                selection_reason = cand.selection_reason
            else:
                provider_obj = cand
                used_provider_name = str(
                    getattr(cand, "provider_name", None)
                    or getattr(cand, "provider", None)
                    or ("gemini" if "gemini" in type(cand).__name__.lower() else "custom")
                )
                used_model_name = str(getattr(cand, "model", None) or "configured-model")

            yield {
                "event": "agent_status",
                "data": {
                    "status": "Thinking",
                    "route": "direct_llm",
                    "selected_supervisor": "master_supervisor",
                    "selected_specialist": None,
                    "selected_provider": used_provider_name,
                    "selected_model": used_model_name,
                    "routing_reason": selection_reason,
                    "fallback_attempts": fallback_attempts,
                },
            }

            if tracker is not None:
                tracker.mark("llm_request_started")
                tracker.llm_call_count += 1

            received_first = False
            generate_stream = getattr(provider_obj, "generate_stream", None)
            provider_t0 = time.perf_counter()
            try:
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
                        result = provider_obj.generate(prompt)
                        text = getattr(result, "text", "") or ""
                        if text:
                            received_first = True
                            if tracker is not None:
                                tracker.mark("llm_first_token")
                            parts.append(text)
                            yield {"event": "message_delta", "data": {"content": text}}
                        usage = getattr(result, "usage", None) or {}
                        if tracker is not None and isinstance(usage, dict):
                            tracker.input_tokens += int(usage.get("input_tokens") or 0)
                            tracker.output_tokens += int(usage.get("output_tokens") or 0)
                last_exc = None
                break
            except ClassifiedProviderError as exc:
                last_exc = exc
                if received_first or exc.category in _NON_RETRYABLE_DIRECT or attempt_idx + 1 >= len(candidates):
                    raise
                fallback_attempts += 1
                logger.warning(
                    "DirectChat fallback triggered provider=%s model=%s category=%s",
                    used_provider_name,
                    used_model_name,
                    exc.category,
                )
                continue
            except Exception as exc:
                last_exc = exc
                diag = getattr(exc, "diagnostics", None)
                is_retryable = isinstance(diag, dict) and bool(diag.get("retryable"))
                if received_first or not is_retryable or attempt_idx + 1 >= len(candidates):
                    raise
                fallback_attempts += 1
                logger.warning(
                    "DirectChat fallback triggered provider=%s model=%s error=%s",
                    used_provider_name,
                    used_model_name,
                    type(exc).__name__,
                )
                continue

        if last_exc is not None and not parts and status != "cancelled":
            raise last_exc

        latency_ms = round((time.perf_counter() - provider_t0) * 1000.0, 2)
        if tracker is not None:
            tracker.mark("llm_completed")
            tracker.gemini_setup_ms = getattr(provider_obj, "client_setup_ms", None)
            call_metrics = getattr(provider_obj, "last_call_metrics", None)
            if isinstance(call_metrics, dict):
                tracker.input_tokens = max(tracker.input_tokens, int(call_metrics.get("input_tokens") or 0))
                tracker.output_tokens = max(tracker.output_tokens, int(call_metrics.get("output_tokens") or 0))

        token_usage = None
        if tracker is not None and (tracker.input_tokens or tracker.output_tokens):
            token_usage = {
                "input_tokens": tracker.input_tokens,
                "output_tokens": tracker.output_tokens,
                "total_tokens": tracker.input_tokens + tracker.output_tokens,
            }

        yield {
            "event": "message_complete",
            "data": {
                "content": "".join(parts),
                "status": status,
                "route": "direct_llm",
                "selected_supervisor": "master_supervisor",
                "selected_specialist": None,
                "selected_provider": used_provider_name,
                "selected_model": used_model_name,
                "routing_reason": selection_reason,
                "fallback_attempts": fallback_attempts,
                "provider_latency_ms": latency_ms,
                "token_usage": token_usage,
            },
        }


_ORIGINAL_CREATE_FAST_CHAT_PROVIDER = create_fast_chat_provider
