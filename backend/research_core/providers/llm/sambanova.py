"""SambaNova Cloud OpenAI-compatible provider adapter (e.g. gpt-oss-120b)."""

from __future__ import annotations

import os
from typing import Any

from research_core.providers.llm.capabilities import get_gateway_model_capability
from research_core.providers.llm.openai_compat import OpenAICompatibleProvider

DEFAULT_SAMBANOVA_BASE_URL = "https://api.sambanova.ai/v1"


class SambaNovaProvider(OpenAICompatibleProvider):
    provider_name = "sambanova"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        max_concurrent_requests: int | None = None,
        **kwargs: Any,
    ) -> None:
        from research_core.config import PlatformSettings

        gw = PlatformSettings.from_env().gateway
        resolved_key = (api_key or os.getenv("SAMBANOVA_API_KEY", "") or gw.sambanova_api_key).strip()
        resolved_model = (model or gw.sambanova_reasoning_model).strip()
        resolved_base = (base_url or gw.sambanova_base_url or DEFAULT_SAMBANOVA_BASE_URL).rstrip("/")
        super().__init__(
            api_key=resolved_key,
            base_url=resolved_base,
            model=resolved_model,
            timeout_seconds=timeout_seconds if timeout_seconds is not None else gw.sambanova_timeout_seconds,
            max_concurrent_requests=(
                max_concurrent_requests
                if max_concurrent_requests is not None
                else gw.sambanova_max_concurrent_requests
            ),
            **kwargs,
        )

    def capability_profile(self, model: str | None = None) -> dict[str, Any]:
        return get_gateway_model_capability("sambanova", model or self.model).to_dict()
