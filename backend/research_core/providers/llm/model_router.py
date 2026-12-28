"""Automatic role-based model routing, capability filtering, escalation, and safe fallback."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from research_core.config import PlatformSettings
from research_core.exceptions import ProviderConfigurationError
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.providers.llm.capabilities import (
    ModelCapabilities,
    get_gateway_model_capability,
    is_model_free_tier_eligible,
)
from research_core.providers.llm.errors import ClassifiedProviderError
from research_core.providers.llm.registry import ProviderRegistry, get_provider_registry

logger = logging.getLogger(__name__)

_ESCALATABLE_REASONS = {
    "schema_validation_failure",
    "insufficient_evidence",
    "high_complexity",
    "conflicting_claims",
    "quality_review_failure",
}

_NON_FALLBACK_CATEGORIES = {
    "invalid_request",
}


@dataclass
class ModelCandidate:
    provider: str
    model: str
    capabilities: ModelCapabilities
    role: str
    priority: int
    note: str = ""


@dataclass
class ModelSelection:
    provider_name: str
    model: str
    provider: LLMProvider
    capabilities: ModelCapabilities
    selection_reason: str
    estimated_token_budget: int
    fallback_candidates: list[dict[str, str]] = field(default_factory=list)


class RoleBasedModelRouter:
    """Automatic role, capability, context-window, and quota-aware LLM selector."""

    def __init__(self, registry: ProviderRegistry | None = None) -> None:
        self._registry = registry or get_provider_registry()

    def role_table(self) -> dict[str, dict[str, Any]]:
        s = PlatformSettings.from_env()
        bindings = s.agents.role_bindings
        out: dict[str, dict[str, Any]] = {}
        for role, (p_prov, p_mod, s_prov, s_mod) in bindings.items():
            out[role] = {
                "primary": {"provider": p_prov, "model": p_mod},
                "secondary": {"provider": s_prov, "model": s_mod} if s_prov and s_mod else None,
            }
        return out

    def should_escalate(self, *, failure_category: str = "", reason: str = "") -> bool:
        """Escalation applies strictly to reasoning/schema quality failures, never auth or bad input."""
        if failure_category in {"authentication_failed", "invalid_request", "invalid_model"}:
            return False
        if reason in _ESCALATABLE_REASONS:
            return True
        if failure_category == "malformed_structured_output":
            return True
        return False

    def _candidate_list(
        self,
        *,
        role: str,
        task_complexity: str = "standard",
        requires_structured_output: bool = False,
        requires_tool_calling: bool = False,
        requires_streaming: bool = False,
        requires_parallel_tool_calls: bool = False,
        estimated_input_tokens: int = 0,
        output_reserve_tokens: int = 2048,
        model_override: tuple[str, str] | None = None,
        escalated: bool = False,
    ) -> list[ModelCandidate]:
        s = PlatformSettings.from_env()
        bindings = s.agents.role_bindings
        raw_candidates: list[tuple[str, str, str]] = []

        if model_override:
            raw_candidates.append((model_override[0], model_override[1], "explicit_override"))

        role_key = role.strip().lower()
        p_prov, p_mod, f_prov, f_mod = bindings.get(
            role_key,
            ("groq", s.gateway.groq_fast_model, "openrouter", s.gateway.openrouter_fast_model or None),
        )

        # Controlled escalation promotes the secondary reasoning candidate ahead of primary.
        if escalated or (task_complexity == "high" and f_prov and f_mod):
            if f_prov and f_mod:
                raw_candidates.append((f_prov, f_mod, "escalated_reasoning_model"))
            raw_candidates.append((p_prov, p_mod, "primary_role_model"))
        else:
            raw_candidates.append((p_prov, p_mod, "primary_role_model"))
            if f_prov and f_mod:
                raw_candidates.append((f_prov, f_mod, "role_fallback_model"))

        # Add general free-tier compatible backups (only if configured at runtime).
        if s.agents.enable_provider_fallback:
            for extra_prov, extra_mod, note in (
                ("groq", s.gateway.groq_fast_model, "groq_fast_backup"),
                ("groq", s.gateway.groq_reasoning_model, "groq_reasoning_backup"),
                ("sambanova", s.gateway.sambanova_reasoning_model, "sambanova_backup"),
                ("openrouter", s.gateway.openrouter_fast_model, "openrouter_free_backup"),
                ("gemini", s.llm.effective_research_model, "gemini_research_backup"),
                ("gemini", s.llm.effective_research_fallback_model, "gemini_fallback_backup"),
            ):
                if extra_mod:
                    raw_candidates.append((extra_prov, extra_mod, note))

        needed_tokens = max(0, int(estimated_input_tokens)) + max(0, int(output_reserve_tokens))
        seen: set[tuple[str, str]] = set()
        eligible: list[ModelCandidate] = []
        free_only = s.gateway.free_tier_only

        for idx, (prov, mod, note) in enumerate(raw_candidates):
            key = (prov.strip().lower(), mod.strip())
            if not key[0] or not key[1] or key in seen:
                continue
            seen.add(key)

            ok_avail, _reason = self._registry.is_runtime_available(key[0], key[1])
            if not ok_avail:
                continue
            caps = get_gateway_model_capability(key[0], key[1])
            if free_only and not is_model_free_tier_eligible(key[0], key[1], caps):
                continue
            if requires_streaming and not caps.supports_streaming:
                continue
            if requires_structured_output and not caps.supports_structured_output:
                continue
            if requires_tool_calling and not caps.supports_tool_calling:
                continue
            if requires_parallel_tool_calls and not caps.supports_parallel_tool_calls:
                continue
            if needed_tokens > 0 and caps.context_window < needed_tokens:
                continue

            eligible.append(
                ModelCandidate(
                    provider=key[0],
                    model=key[1],
                    capabilities=caps,
                    role=role_key,
                    priority=idx,
                    note=note,
                )
            )

        # Preserve configured priority; break ties only inside non-primary backups by lower latency.
        return eligible

    def _build_selection(
        self,
        cand: ModelCandidate,
        *,
        task_complexity: str,
        output_reserve_tokens: int,
        system_instruction: str,
        fallbacks: list[dict[str, str]] | None = None,
    ) -> ModelSelection:
        provider = self._registry.create_provider(
            cand.provider,
            model=cand.model,
            system_instruction=system_instruction,
            max_output_tokens=min(
                output_reserve_tokens,
                cand.capabilities.max_output_tokens or output_reserve_tokens,
            ),
        )
        return ModelSelection(
            provider_name=cand.provider,
            model=cand.model,
            provider=provider,
            capabilities=cand.capabilities,
            selection_reason=f"{cand.note} (role={cand.role}, complexity={task_complexity})",
            estimated_token_budget=cand.capabilities.context_window,
            fallback_candidates=list(fallbacks or []),
        )

    def candidate_selections(
        self,
        *,
        role: str,
        task_complexity: str = "standard",
        requires_structured_output: bool = False,
        requires_tool_calling: bool = False,
        requires_streaming: bool = False,
        requires_parallel_tool_calls: bool = False,
        estimated_input_tokens: int = 0,
        output_reserve_tokens: int = 2048,
        system_instruction: str = "",
        model_override: tuple[str, str] | None = None,
        escalated: bool = False,
    ) -> list[ModelSelection]:
        candidates = self._candidate_list(
            role=role,
            task_complexity=task_complexity,
            requires_structured_output=requires_structured_output,
            requires_tool_calling=requires_tool_calling,
            requires_streaming=requires_streaming,
            requires_parallel_tool_calls=requires_parallel_tool_calls,
            estimated_input_tokens=estimated_input_tokens,
            output_reserve_tokens=output_reserve_tokens,
            model_override=model_override,
            escalated=escalated,
        )
        if not candidates:
            raise ProviderConfigurationError(
                f"No runtime-available free-tier model satisfies role='{role}', "
                f"structured_output={requires_structured_output}, tool_calling={requires_tool_calling}, "
                f"streaming={requires_streaming}, estimated_tokens={estimated_input_tokens + output_reserve_tokens}."
            )
        max_attempts = 1 + max(0, self._registry.settings.gateway.max_provider_fallbacks)
        chosen_candidates = list(candidates[:max_attempts])
        if self._registry.settings.agents.enable_provider_fallback:
            seen_providers = {c.provider for c in chosen_candidates}
            for extra in candidates[max_attempts:]:
                if extra.provider not in seen_providers:
                    chosen_candidates.append(extra)
                    seen_providers.add(extra.provider)
                    # Always allow reaching distinct backup providers (including Gemini) cleanly.
                    if len(chosen_candidates) >= max_attempts + 2:
                        break

        out: list[ModelSelection] = []
        for idx, cand in enumerate(chosen_candidates):
            fallbacks = [
                {"provider": c.provider, "model": c.model, "note": c.note}
                for c in chosen_candidates[idx + 1 :]
            ]
            out.append(
                self._build_selection(
                    cand,
                    task_complexity=task_complexity,
                    output_reserve_tokens=output_reserve_tokens,
                    system_instruction=system_instruction,
                    fallbacks=fallbacks,
                )
            )
        return out

    def select(
        self,
        *,
        role: str,
        task_complexity: str = "standard",
        requires_structured_output: bool = False,
        requires_tool_calling: bool = False,
        requires_streaming: bool = False,
        requires_parallel_tool_calls: bool = False,
        estimated_input_tokens: int = 0,
        output_reserve_tokens: int = 2048,
        system_instruction: str = "",
        model_override: tuple[str, str] | None = None,
        escalated: bool = False,
    ) -> ModelSelection:
        return self.candidate_selections(
            role=role,
            task_complexity=task_complexity,
            requires_structured_output=requires_structured_output,
            requires_tool_calling=requires_tool_calling,
            requires_streaming=requires_streaming,
            requires_parallel_tool_calls=requires_parallel_tool_calls,
            estimated_input_tokens=estimated_input_tokens,
            output_reserve_tokens=output_reserve_tokens,
            system_instruction=system_instruction,
            model_override=model_override,
            escalated=escalated,
        )[0]

    def generate_with_fallback(
        self,
        prompt: str | list[Any],
        *,
        role: str,
        task_complexity: str = "standard",
        requires_structured_output: bool = False,
        requires_tool_calling: bool = False,
        estimated_input_tokens: int = 0,
        output_reserve_tokens: int = 2048,
        system_instruction: str = "",
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
        temperature: float = 0.2,
    ) -> tuple[LLMResponse, ModelSelection]:
        """Select primary and attempt bounded compatible fallback on transient/quota errors."""
        candidates = self._candidate_list(
            role=role,
            task_complexity=task_complexity,
            requires_structured_output=requires_structured_output,
            requires_tool_calling=requires_tool_calling,
            requires_streaming=False,
            estimated_input_tokens=estimated_input_tokens,
            output_reserve_tokens=output_reserve_tokens,
        )
        if not candidates:
            raise ProviderConfigurationError(f"No compatible configured LLM provider available for role '{role}'.")

        max_attempts = 1 + max(0, self._registry.settings.gateway.max_provider_fallbacks)
        last_error: Exception | None = None
        attempts_trace: list[dict[str, Any]] = []

        for idx, cand in enumerate(chosen_candidates_for_sync := (candidates[: max_attempts + 2] if self._registry.settings.agents.enable_provider_fallback else candidates[:max_attempts])):
            prov = self._registry.create_provider(
                cand.provider,
                model=cand.model,
                system_instruction=system_instruction,
                max_output_tokens=min(
                    output_reserve_tokens,
                    cand.capabilities.max_output_tokens or output_reserve_tokens,
                ),
            )
            sel = ModelSelection(
                provider_name=cand.provider,
                model=cand.model,
                provider=prov,
                capabilities=cand.capabilities,
                selection_reason=f"{cand.note} (role={cand.role})",
                estimated_token_budget=cand.capabilities.context_window,
                fallback_candidates=[],
            )
            self._registry.health_tracker.record_router_metric("attempts", 1)
            if idx > 0:
                self._registry.health_tracker.record_router_metric("fallbacks", 1)
            try:
                resp = prov.generate(
                    prompt,
                    model=cand.model,
                    temperature=temperature,
                    response_mime_type=response_mime_type,
                    response_schema=response_schema,
                )
                self._registry.health_tracker.record_router_metric("successes", 1)
                return resp, sel
            except ClassifiedProviderError as exc:
                last_error = exc
                attempts_trace.append({"provider": cand.provider, "model": cand.model, "category": exc.category})
                if exc.category in _NON_FALLBACK_CATEGORIES:
                    self._registry.health_tracker.record_router_metric("failures", 1)
                    raise
                logger.warning(
                    "Model fallback triggered role=%s failed=%s:%s category=%s",
                    role,
                    cand.provider,
                    cand.model,
                    exc.category,
                )
                continue
            except Exception as exc:
                last_error = exc
                attempts_trace.append({"provider": cand.provider, "model": cand.model, "category": type(exc).__name__})
                logger.warning(
                    "Model fallback triggered role=%s failed=%s:%s error=%s",
                    role,
                    cand.provider,
                    cand.model,
                    type(exc).__name__,
                )
                continue

        self._registry.health_tracker.record_router_metric("failures", 1)
        assert last_error is not None
        raise last_error
