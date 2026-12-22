"""Groq LLM provider adapter (qwen/qwen3.8-27b, openai/gpt-oss-120b) over OpenAI-compatible API."""

from __future__ import annotations

import os
from typing import Any

from key_pool import collect_keys, env_keys
from research_core.providers.llm.capabilities import get_gateway_model_capability
from research_core.providers.llm.openai_compat import OpenAICompatibleProvider

GROQ_BASE_URL = "https://api.groq.com/openai/v1"


def resolve_groq_api_key() -> str:
    keys = env_keys("GROQ_API_KEY") or collect_keys("GROQ_API_KEY")
    if keys:
        return keys[0]
    return os.getenv("GROQ_API_KEY", "").strip()


class GroqProvider(OpenAICompatibleProvider):
    provider_name = "groq"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str = GROQ_BASE_URL,
        timeout_seconds: float | None = None,
        max_output_tokens: int | None = None,
        max_concurrent_requests: int | None = None,
        **kwargs: Any,
    ) -> None:
        from research_core.config import PlatformSettings

        gw = PlatformSettings.from_env().gateway
        resolved_key = (api_key or resolve_groq_api_key() or gw.groq_api_key).strip()
        resolved_model = (model or gw.groq_fast_model).strip()
        super().__init__(
            api_key=resolved_key,
            base_url=base_url or GROQ_BASE_URL,
            model=resolved_model,
            timeout_seconds=timeout_seconds if timeout_seconds is not None else gw.groq_timeout_seconds,
            max_output_tokens=max_output_tokens if max_output_tokens is not None else gw.groq_max_output_tokens,
            max_concurrent_requests=(
                max_concurrent_requests
                if max_concurrent_requests is not None
                else gw.groq_max_concurrent_requests
            ),
            **kwargs,
        )

    def capability_profile(self, model: str | None = None) -> dict[str, Any]:
        return get_gateway_model_capability("groq", model or self.model).to_dict()
