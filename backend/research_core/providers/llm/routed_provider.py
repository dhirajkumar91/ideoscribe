"""Centralized routed LLM provider adapter wrapping RoleBasedModelRouter & ProviderRegistry.

All API routes and domain services obtain an LLMProvider through
`get_routed_llm_provider(role=..., ...)` instead of instantiating Gemini, Groq,
SambaNova, or OpenRouter directly.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Iterator

from research_core.exceptions import ProviderConfigurationError
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.providers.llm.errors import ClassifiedProviderError
from research_core.providers.llm.model_router import RoleBasedModelRouter
from research_core.providers.llm.registry import ProviderRegistry, get_provider_registry

logger = logging.getLogger(__name__)

# Only permanent request-body errors stop cross-provider failover.
_NON_FAILOVER_CATEGORIES = frozenset({"invalid_request"})


class RoutedLLMProvider(LLMProvider):
    """Drop-in LLMProvider backed by RoleBasedModelRouter with immediate cross-provider failover."""

    def __init__(
        self,
        *,
        role: str,
        task_complexity: str = "standard",
        requires_structured_output: bool = False,
        requires_tool_calling: bool = False,
        requires_streaming: bool = False,
        system_instruction: str = "",
        max_output_tokens: int = 4096,
        router: RoleBasedModelRouter | None = None,
        registry: ProviderRegistry | None = None,
    ) -> None:
        self.role = (role or "research_supervisor").strip().lower()
        self.task_complexity = task_complexity
        self.requires_structured_output = requires_structured_output
        self.requires_tool_calling = requires_tool_calling
        self.requires_streaming = requires_streaming
        self.system_instruction = system_instruction
        self.max_output_tokens = max(256, int(max_output_tokens))
        self._registry = registry
        self._router = router
        self.last_call_metrics: dict[str, Any] = {}
        self.provider_name: str = "routed"
        self.model: str = "auto"

    def _active_registry(self) -> ProviderRegistry:
        return self._registry or get_provider_registry()

    def _active_router(self) -> RoleBasedModelRouter:
        return self._router or RoleBasedModelRouter(self._active_registry())

    @staticmethod
    def _reject_binary_payload(prompt: str | list[Any]) -> None:
        if isinstance(prompt, (bytes, bytearray, memoryview)):
            raise ClassifiedProviderError(
                "Raw binary PDF bytes must be pre-extracted to text before calling RoutedLLMProvider.",
                category="unsupported_feature",
                provider="routed",
                http_status=400,
                retryable=False,
            )
        if isinstance(prompt, list):
            for item in prompt:
                if isinstance(item, (bytes, bytearray, memoryview)):
                    raise ClassifiedProviderError(
                        "Raw binary PDF bytes must be pre-extracted to text before calling RoutedLLMProvider.",
                        category="unsupported_feature",
                        provider="routed",
                        http_status=400,
                        retryable=False,
                    )
                if isinstance(item, dict) and isinstance(item.get("content"), (bytes, bytearray, memoryview)):
                    raise ClassifiedProviderError(
                        "Raw binary PDF bytes must be pre-extracted to text before calling RoutedLLMProvider.",
                        category="unsupported_feature",
                        provider="routed",
                        http_status=400,
                        retryable=False,
                    )

    @classmethod
    def _estimate_input_tokens(cls, prompt: str | list[Any]) -> int:
        cls._reject_binary_payload(prompt)
        if isinstance(prompt, str):
            return max(1, (len(prompt) + 3) // 4)
        text_parts: list[str] = []
        for item in prompt:
            if isinstance(item, str):
                text_parts.append(item)
            elif isinstance(item, dict):
                text_parts.append(str(item.get("content", "")))
            else:
                text_parts.append(str(item))
        return max(1, (len("\n\n".join(text_parts)) + 3) // 4)

    def usable_input_budget(
        self,
        *,
        system_prompt: str = "",
        output_reserve_tokens: int | None = None,
        requires_structured_output: bool | None = None,
        conservative: bool = False,
    ) -> int:
        """Compute usable input token budget from runtime-available routed candidates."""
        from research_core.services.paper_batch.context_budget import ContextBudgetManager

        reserve = int(output_reserve_tokens if output_reserve_tokens is not None else self.max_output_tokens)
        req_struct = self.requires_structured_output if requires_structured_output is None else requires_structured_output
        candidates = self._build_candidates(
            "",
            requires_structured_output=req_struct,
            requires_tool_calling=self.requires_tool_calling,
            requires_streaming=self.requires_streaming,
            output_reserve_tokens=reserve,
        )
        if not candidates:
            raise ProviderConfigurationError(f"No eligible LLM model available for role='{self.role}'.")
        budget = ContextBudgetManager()
        budgets: list[int] = []
        for sel in candidates:
            chk = budget.check(
                provider=sel.provider_name,
                model=sel.model,
                system_prompt=system_prompt or self.system_instruction,
                output_reserve_tokens=reserve,
            )
            budgets.append(max(512, chk.usable_limit - chk.breakdown["system_prompt"] - chk.breakdown["output_reserve"]))
        return min(budgets) if conservative else budgets[0]

    def max_output_budget(
        self,
        *,
        estimated_input_tokens: int = 0,
        requires_structured_output: bool | None = None,
    ) -> int:
        """Return the primary eligible candidate's max_output_tokens capability."""
        req_struct = self.requires_structured_output if requires_structured_output is None else requires_structured_output
        router = self._active_router()
        candidates = router.candidate_selections(
            role=self.role,
            task_complexity=self.task_complexity,
            requires_structured_output=req_struct,
            requires_tool_calling=self.requires_tool_calling,
            requires_streaming=self.requires_streaming,
            estimated_input_tokens=estimated_input_tokens,
            output_reserve_tokens=2048,
            system_instruction=self.system_instruction,
        )
        if not candidates:
            return self.max_output_tokens
        cap = candidates[0].capabilities.max_output_tokens
        return int(cap) if cap else self.max_output_tokens

    def _build_candidates(
        self,
        prompt: str | list[Any],
        *,
        requires_structured_output: bool,
        requires_tool_calling: bool,
        requires_streaming: bool,
        output_reserve_tokens: int,
    ):
        router = self._active_router()
        return router.candidate_selections(
            role=self.role,
            task_complexity=self.task_complexity,
            requires_structured_output=requires_structured_output,
            requires_tool_calling=requires_tool_calling,
            requires_streaming=requires_streaming,
            estimated_input_tokens=self._estimate_input_tokens(prompt),
            output_reserve_tokens=output_reserve_tokens,
            system_instruction=self.system_instruction,
        )

    def generate(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
        max_output_tokens: int | None = None,
        requires_tool_calling: bool | None = None,
    ) -> LLMResponse:
        reg = self._active_registry()
        req_struct = bool(
            self.requires_structured_output
            or response_schema is not None
            or response_mime_type == "application/json"
        )
        req_tools = self.requires_tool_calling if requires_tool_calling is None else bool(requires_tool_calling)
        out_reserve = max_output_tokens or self.max_output_tokens
        candidates = self._build_candidates(
            prompt,
            requires_structured_output=req_struct,
            requires_tool_calling=req_tools,
            requires_streaming=False,
            output_reserve_tokens=out_reserve,
        )
        if not candidates:
            raise ProviderConfigurationError(f"No eligible LLM model available for role='{self.role}'.")

        attempts: list[dict[str, Any]] = []
        last_error: Exception | None = None
        seen: set[tuple[str, str]] = set()
        t_total = time.perf_counter()

        for idx, sel in enumerate(candidates):
            pair = (sel.provider_name, sel.model)
            if pair in seen:
                continue
            seen.add(pair)
            t0 = time.perf_counter()
            reg.health_tracker.record_router_metric("attempts", 1)
            if idx > 0:
                reg.health_tracker.record_router_metric("fallbacks", 1)
            try:
                call_kwargs: dict[str, Any] = {
                    "temperature": temperature,
                    "response_mime_type": response_mime_type,
                    "response_schema": response_schema,
                    "max_output_tokens": out_reserve,
                }
                resp = sel.provider.generate(prompt, model=sel.model, **call_kwargs)
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                self.provider_name = sel.provider_name
                self.model = sel.model
                usage = dict(resp.usage or {})
                in_tok = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
                out_tok = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
                tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
                self.last_call_metrics = {
                    "provider": sel.provider_name,
                    "model": sel.model,
                    "role": self.role,
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "total_tokens": tot_tok,
                    "latency_ms": latency_ms,
                    "total_elapsed_ms": round((time.perf_counter() - t_total) * 1000.0, 2),
                    "fallback_attempts": idx,
                    "attempts": attempts,
                }
                reg.health_tracker.record_router_metric("successes", 1)
                return resp
            except ClassifiedProviderError as exc:
                last_error = exc
                attempts.append(
                    {
                        "provider": sel.provider_name,
                        "model": sel.model,
                        "category": exc.category,
                        "limit_scope": exc.limit_scope,
                        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    }
                )
                if exc.category in _NON_FAILOVER_CATEGORIES:
                    reg.health_tracker.record_router_metric("failures", 1)
                    raise
                logger.warning(
                    "routed_provider_failover role=%s failed=%s:%s category=%s scope=%s",
                    self.role,
                    sel.provider_name,
                    sel.model,
                    exc.category,
                    exc.limit_scope,
                )
                continue
            except Exception as exc:
                last_error = exc
                diag = getattr(exc, "diagnostics", None) or {}
                cat = str(diag.get("provider_error_classification") or type(exc).__name__)
                attempts.append(
                    {
                        "provider": sel.provider_name,
                        "model": sel.model,
                        "category": cat,
                        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    }
                )
                if cat in {"invalid_model_request", "invalid_structured_output_schema"}:
                    reg.health_tracker.record_router_metric("failures", 1)
                    raise
                logger.warning(
                    "routed_provider_failover role=%s failed=%s:%s category=%s",
                    self.role,
                    sel.provider_name,
                    sel.model,
                    cat,
                )
                continue

        reg.health_tracker.record_router_metric("failures", 1)
        if last_error is not None:
            raise last_error
        raise ProviderConfigurationError(f"All eligible providers failed for role='{self.role}'.")

    def generate_stream(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_output_tokens: int | None = None,
    ) -> Iterator[str]:
        reg = self._active_registry()
        out_reserve = max_output_tokens or self.max_output_tokens
        candidates = self._build_candidates(
            prompt,
            requires_structured_output=False,
            requires_tool_calling=self.requires_tool_calling,
            requires_streaming=True,
            output_reserve_tokens=out_reserve,
        )
        if not candidates:
            raise ProviderConfigurationError(f"No eligible streaming LLM model available for role='{self.role}'.")

        last_error: Exception | None = None
        seen: set[tuple[str, str]] = set()
        for idx, sel in enumerate(candidates):
            pair = (sel.provider_name, sel.model)
            if pair in seen:
                continue
            seen.add(pair)
            emitted = False
            t0 = time.perf_counter()
            reg.health_tracker.record_router_metric("attempts", 1)
            if idx > 0:
                reg.health_tracker.record_router_metric("fallbacks", 1)
            try:
                stream_fn = getattr(sel.provider, "generate_stream", None)
                if callable(stream_fn):
                    for chunk in stream_fn(
                        prompt,
                        model=sel.model,
                        temperature=temperature,
                        max_output_tokens=out_reserve,
                    ):
                        if chunk:
                            emitted = True
                            yield chunk
                else:
                    resp = sel.provider.generate(
                        prompt,
                        model=sel.model,
                        temperature=temperature,
                        max_output_tokens=out_reserve,
                    )
                    if resp.text:
                        emitted = True
                        yield resp.text
                self.provider_name = sel.provider_name
                self.model = sel.model
                sub_metrics = getattr(sel.provider, "last_call_metrics", None) or {}
                self.last_call_metrics = {
                    **sub_metrics,
                    "provider": sel.provider_name,
                    "model": sel.model,
                    "role": self.role,
                    "fallback_attempts": idx,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                }
                reg.health_tracker.record_router_metric("successes", 1)
                return
            except ClassifiedProviderError as exc:
                last_error = exc
                if emitted or exc.category in _NON_FAILOVER_CATEGORIES:
                    reg.health_tracker.record_router_metric("failures", 1)
                    raise
                logger.warning(
                    "routed_stream_failover role=%s failed=%s:%s category=%s",
                    self.role,
                    sel.provider_name,
                    sel.model,
                    exc.category,
                )
                continue
            except Exception as exc:
                last_error = exc
                if emitted:
                    reg.health_tracker.record_router_metric("failures", 1)
                    raise
                logger.warning(
                    "routed_stream_failover role=%s failed=%s:%s error=%s",
                    self.role,
                    sel.provider_name,
                    sel.model,
                    type(exc).__name__,
                )
                continue

        reg.health_tracker.record_router_metric("failures", 1)
        if last_error is not None:
            raise last_error
        raise ProviderConfigurationError(f"All eligible streaming providers failed for role='{self.role}'.")


def get_routed_llm_provider(
    *,
    role: str = "research_supervisor",
    task_complexity: str = "standard",
    requires_structured_output: bool = False,
    requires_tool_calling: bool = False,
    requires_streaming: bool = False,
    system_instruction: str = "",
    max_output_tokens: int = 4096,
    router: RoleBasedModelRouter | None = None,
    registry: ProviderRegistry | None = None,
) -> RoutedLLMProvider:
    """Single centralized dependency-injection entry point for AI-powered routes & services."""
    return RoutedLLMProvider(
        role=role,
        task_complexity=task_complexity,
        requires_structured_output=requires_structured_output,
        requires_tool_calling=requires_tool_calling,
        requires_streaming=requires_streaming,
        system_instruction=system_instruction,
        max_output_tokens=max_output_tokens,
        router=router,
        registry=registry,
    )
