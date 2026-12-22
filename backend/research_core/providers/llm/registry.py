"""Central registry managing configured vs runtime-available LLM providers."""

from __future__ import annotations

import os
import threading
from typing import Any

from key_pool import collect_keys, env_keys
from research_core.config import PlatformSettings, get_settings
from research_core.exceptions import ProviderConfigurationError
from research_core.providers.llm.base import LLMProvider
from research_core.providers.llm.capabilities import (
    ModelCapabilities,
    get_gateway_model_capability,
    is_model_free_tier_eligible,
    list_gateway_capabilities,
)
from research_core.providers.llm.gemini import GeminiProvider, get_provider_health_snapshot
from research_core.providers.llm.groq import GroqProvider, resolve_groq_api_key
from research_core.providers.llm.openrouter import OpenRouterProvider
from research_core.providers.llm.provider_health import (
    ProviderHealthTracker,
    ProviderUsageTracker,
)
from research_core.providers.llm.quota_manager import ProviderQuotaManager
from research_core.providers.llm.sambanova import SambaNovaProvider


class ProviderRegistry:
    """Tracks configured credentials separately from runtime availability/health."""

    def __init__(self, settings: PlatformSettings | None = None) -> None:
        self._explicit_settings = settings is not None
        self._settings = settings or get_settings()
        gw = self._settings.gateway
        self.quota_manager = ProviderQuotaManager(
            free_tier_only=gw.free_tier_only,
            allow_paid_requests=gw.allow_paid_requests,
            default_cooldown_seconds=gw.provider_cooldown_seconds,
        )
        self.quota_manager.configure_concurrency("groq", gw.groq_max_concurrent_requests)
        self.quota_manager.configure_concurrency("sambanova", gw.sambanova_max_concurrent_requests)
        self.quota_manager.configure_concurrency("openrouter", gw.openrouter_max_concurrent_requests)
        self.quota_manager.configure_concurrency("gemini", self._settings.llm.research_max_concurrency)

        self.health_tracker = ProviderHealthTracker(
            failure_threshold=self._settings.llm.provider_cb_failure_threshold,
            default_cooldown_seconds=gw.provider_cooldown_seconds,
        )
        self.usage_tracker = ProviderUsageTracker()

    def _active_settings(self) -> PlatformSettings:
        if self._explicit_settings:
            return self._settings
        return PlatformSettings.from_env()

    @property
    def settings(self) -> PlatformSettings:
        return self._active_settings()

    def refresh_settings(self) -> PlatformSettings:
        self._explicit_settings = False
        self._settings = get_settings(reload=True)
        gw = self._settings.gateway
        self.quota_manager.configure_concurrency("groq", gw.groq_max_concurrent_requests)
        self.quota_manager.configure_concurrency("sambanova", gw.sambanova_max_concurrent_requests)
        self.quota_manager.configure_concurrency("openrouter", gw.openrouter_max_concurrent_requests)
        self.quota_manager.configure_concurrency("gemini", self._settings.llm.research_max_concurrency)
        return self._settings

    def is_provider_configured(self, provider: str) -> bool:
        prov = (provider or "").strip().lower()
        s = self._active_settings()
        if prov == "groq":
            return bool(resolve_groq_api_key() or s.gateway.groq_api_key)
        if prov == "sambanova":
            return bool(os.getenv("SAMBANOVA_API_KEY", "").strip() or s.gateway.sambanova_api_key)
        if prov == "openrouter":
            has_key = bool(os.getenv("OPENROUTER_API_KEY", "").strip() or s.gateway.openrouter_api_key)
            has_model = bool(s.gateway.openrouter_fast_model or s.gateway.openrouter_reasoning_model)
            return has_key and has_model
        if prov == "gemini":
            if s.llm.api_mode == "agent_platform":
                return bool(s.llm.google_cloud_project)
            return bool(
                os.getenv("GEMINI_API_KEY", "").strip()
                or s.llm.gemini_api_key
                or env_keys("GEMINI_API_KEY")
                or collect_keys("GEMINI_API_KEY")
            )
        return False

    def is_runtime_available(self, provider: str, model: str | None = None) -> tuple[bool, str]:
        prov = (provider or "").strip().lower()
        s = self._active_settings()
        if not self.is_provider_configured(prov):
            return False, f"{prov} is not configured"
        if model and s.gateway.free_tier_only:
            if not is_model_free_tier_eligible(prov, model):
                return False, f"Model '{model}' blocked by free-tier-only policy"
        if not self.health_tracker.is_available(prov, model):
            return False, f"{prov} circuit/health is currently unavailable"
        if model and not self.quota_manager.has_quota(prov, model):
            return False, f"{prov}:{model} quota cooldown active"
        return True, "available"

    def default_model_for(self, provider: str, *, prefer_reasoning: bool = False) -> str:
        prov = (provider or "").strip().lower()
        s = self._active_settings()
        if prov == "groq":
            return s.gateway.groq_reasoning_model if prefer_reasoning else s.gateway.groq_fast_model
        if prov == "sambanova":
            return s.gateway.sambanova_reasoning_model
        if prov == "openrouter":
            if prefer_reasoning and s.gateway.openrouter_reasoning_model:
                return s.gateway.openrouter_reasoning_model
            return s.gateway.openrouter_fast_model or s.gateway.openrouter_reasoning_model
        if prov == "gemini":
            return s.llm.effective_reasoning_model if prefer_reasoning else s.llm.effective_research_model
        return ""

    def create_provider(
        self,
        provider: str,
        *,
        model: str | None = None,
        system_instruction: str = "",
        max_output_tokens: int | None = None,
    ) -> LLMProvider:
        prov = (provider or "").strip().lower()
        s = self._active_settings()
        if not self.is_provider_configured(prov):
            raise ProviderConfigurationError(f"Provider '{prov}' is not configured.")
        target_model = (model or self.default_model_for(prov)).strip()
        if s.gateway.free_tier_only and not is_model_free_tier_eligible(prov, target_model):
            raise ProviderConfigurationError(
                f"Model '{target_model}' on '{prov}' is not permitted in LLM_FREE_TIER_ONLY=true mode."
            )

        if prov == "groq":
            return GroqProvider(
                model=target_model,
                system_instruction=system_instruction,
                max_output_tokens=max_output_tokens,
                quota_manager=self.quota_manager,
                health_tracker=self.health_tracker,
                usage_tracker=self.usage_tracker,
            )
        if prov == "sambanova":
            return SambaNovaProvider(
                model=target_model,
                system_instruction=system_instruction,
                max_output_tokens=max_output_tokens,
                quota_manager=self.quota_manager,
                health_tracker=self.health_tracker,
                usage_tracker=self.usage_tracker,
            )
        if prov == "openrouter":
            return OpenRouterProvider(
                model=target_model,
                system_instruction=system_instruction,
                max_output_tokens=max_output_tokens,
                free_tier_only=s.gateway.free_tier_only,
                quota_manager=self.quota_manager,
                health_tracker=self.health_tracker,
                usage_tracker=self.usage_tracker,
            )
        if prov == "gemini":
            return GeminiProvider(
                model=target_model or s.llm.effective_research_model,
                fallback_model=s.llm.effective_research_fallback_model,
                max_retries=s.llm.max_retries,
                request_interval=s.llm.min_request_interval,
                timeout_seconds=s.llm.timeout_seconds,
                max_output_tokens=max_output_tokens or 4096,
                system_instruction=system_instruction or None,
                lane="research_workflow",
                max_concurrency=s.llm.research_max_concurrency,
                cb_failure_threshold=s.llm.provider_cb_failure_threshold,
                cb_cooldown_seconds=s.llm.provider_cb_cooldown_seconds,
            )
        raise ProviderConfigurationError(f"Unsupported LLM provider '{provider}'.")

    def provider_diagnostics(self) -> list[dict[str, Any]]:
        s = self._active_settings()
        out: list[dict[str, Any]] = []
        for prov in ("groq", "sambanova", "openrouter", "gemini"):
            configured = self.is_provider_configured(prov)
            default_mod = self.default_model_for(prov)
            avail, reason = self.is_runtime_available(prov, default_mod or None)
            caps: ModelCapabilities | None = (
                get_gateway_model_capability(prov, default_mod) if default_mod else None
            )
            out.append(
                {
                    "provider": prov,
                    "configured": configured,
                    "runtime_available": avail,
                    "availability_reason": reason,
                    "default_model": default_mod or None,
                    "free_tier_only": s.gateway.free_tier_only,
                    "capabilities": caps.to_dict() if caps else None,
                    "avg_latency_ms": self.health_tracker.avg_latency_ms(prov, default_mod or None),
                }
            )
        return out

    def diagnostics_snapshot(self) -> dict[str, Any]:
        return {
            "providers": self.provider_diagnostics(),
            "gateway_health": self.health_tracker.snapshot(),
            "gemini_circuit_health": get_provider_health_snapshot(),
            "quota": self.quota_manager.status_snapshot(),
            "usage": self.usage_tracker.snapshot(),
            "capabilities": list_gateway_capabilities(),
        }


_DEFAULT_REGISTRY_LOCK = threading.Lock()
_DEFAULT_REGISTRY: ProviderRegistry | None = None


def get_provider_registry(*, reset: bool = False) -> ProviderRegistry:
    global _DEFAULT_REGISTRY
    with _DEFAULT_REGISTRY_LOCK:
        if _DEFAULT_REGISTRY is None or reset:
            _DEFAULT_REGISTRY = ProviderRegistry()
        return _DEFAULT_REGISTRY
