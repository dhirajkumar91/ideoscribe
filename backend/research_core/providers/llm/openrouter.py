"""OpenRouter free-tier-enforced OpenAI-compatible provider adapter."""

from __future__ import annotations

import os
from typing import Any

from research_core.exceptions import ProviderConfigurationError
from research_core.providers.llm.capabilities import (
    get_gateway_model_capability,
    is_model_free_tier_eligible,
)
from research_core.providers.llm.openai_compat import OpenAICompatibleProvider

DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class OpenRouterProvider(OpenAICompatibleProvider):
    provider_name = "openrouter"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        max_concurrent_requests: int | None = None,
        free_tier_only: bool | None = None,
        **kwargs: Any,
    ) -> None:
        from research_core.config import PlatformSettings

        gw = PlatformSettings.from_env().gateway
        resolved_key = (api_key or os.getenv("OPENROUTER_API_KEY", "") or gw.openrouter_api_key).strip()
        resolved_model = (model or gw.openrouter_fast_model or gw.openrouter_reasoning_model).strip()
        if not resolved_model:
            raise ProviderConfigurationError(
                "OpenRouter model ID is not configured (set OPENROUTER_FAST_MODEL or OPENROUTER_REASONING_MODEL to a ':free' model)."
            )
        enforce_free = gw.free_tier_only if free_tier_only is None else free_tier_only
        if enforce_free and not is_model_free_tier_eligible("openrouter", resolved_model):
            raise ProviderConfigurationError(
                f"Blocked OpenRouter model '{resolved_model}' because LLM_FREE_TIER_ONLY=true requires a ':free' model identifier."
            )

        headers: dict[str, str] = {"X-Title": gw.openrouter_app_name or "Ideoscribe"}
        if gw.openrouter_site_url:
            headers["HTTP-Referer"] = gw.openrouter_site_url
        merged_headers = {**headers, **(kwargs.pop("extra_headers", None) or {})}

        resolved_base = (base_url or gw.openrouter_base_url or DEFAULT_OPENROUTER_BASE_URL).rstrip("/")
        super().__init__(
            api_key=resolved_key,
            base_url=resolved_base,
            model=resolved_model,
            timeout_seconds=timeout_seconds if timeout_seconds is not None else gw.openrouter_timeout_seconds,
            max_concurrent_requests=(
                max_concurrent_requests
                if max_concurrent_requests is not None
                else gw.openrouter_max_concurrent_requests
            ),
            extra_headers=merged_headers,
            **kwargs,
        )

    def capability_profile(self, model: str | None = None) -> dict[str, Any]:
        return get_gateway_model_capability("openrouter", model or self.model).to_dict()
