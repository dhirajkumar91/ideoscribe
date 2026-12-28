"""Provider-specific model capability registry for the shared LLM gateway."""

from __future__ import annotations

import threading
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class ModelCapabilities:
    """Explicit capability profile scoped to a specific provider and hosted model ID."""

    context_window: int
    max_output_tokens: int | None
    supports_streaming: bool
    supports_structured_output: bool
    supports_tool_calling: bool
    supports_parallel_tool_calls: bool
    supports_vision: bool
    supports_reasoning_controls: bool
    verified: bool
    provider: str = ""
    model: str = ""
    free_tier_eligible: bool = True
    supports_json_schema: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_LOCK = threading.Lock()

# Conservative capability table indexed by (provider, model_id).
# Parallel tool calling is disabled by default on GPT-OSS 120B endpoints.
_CAPABILITIES: dict[tuple[str, str], ModelCapabilities] = {
    ("groq", "qwen/qwen3.8-27b"): ModelCapabilities(
        context_window=131_072,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_structured_output=True,
        supports_tool_calling=True,
        supports_parallel_tool_calls=True,
        supports_vision=False,
        supports_reasoning_controls=True,
        verified=True,
        provider="groq",
        model="qwen/qwen3.8-27b",
        free_tier_eligible=True,
    ),
    ("groq", "openai/gpt-oss-120b"): ModelCapabilities(
        context_window=131_072,
        max_output_tokens=32_768,
        supports_streaming=True,
        supports_structured_output=True,
        supports_tool_calling=True,
        supports_parallel_tool_calls=False,
        supports_vision=False,
        supports_reasoning_controls=True,
        verified=True,
        provider="groq",
        model="openai/gpt-oss-120b",
        free_tier_eligible=True,
        supports_json_schema=True,
    ),
    ("sambanova", "gpt-oss-120b"): ModelCapabilities(
        context_window=131_072,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_structured_output=True,
        supports_tool_calling=True,
        supports_parallel_tool_calls=False,
        supports_vision=False,
        supports_reasoning_controls=True,
        verified=True,
        provider="sambanova",
        model="gpt-oss-120b",
        free_tier_eligible=True,
    ),
    ("gemini", "gemini-3.8-flash"): ModelCapabilities(
        context_window=1_048_576,
        max_output_tokens=65_536,
        supports_streaming=True,
        supports_structured_output=True,
        supports_tool_calling=True,
        supports_parallel_tool_calls=True,
        supports_vision=True,
        supports_reasoning_controls=True,
        verified=True,
        provider="gemini",
        model="gemini-3.8-flash",
        free_tier_eligible=True,
        supports_json_schema=True,
    ),
    ("gemini", "gemini-3.5-flash-lite"): ModelCapabilities(
        context_window=1_048_576,
        max_output_tokens=32_768,
        supports_streaming=True,
        supports_structured_output=True,
        supports_tool_calling=True,
        supports_parallel_tool_calls=False,
        supports_vision=True,
        supports_reasoning_controls=False,
        verified=True,
        provider="gemini",
        model="gemini-3.5-flash-lite",
        free_tier_eligible=True,
        supports_json_schema=True,
    ),
    ("gemini", "gemini-2.5-flash"): ModelCapabilities(
        context_window=1_048_576,
        max_output_tokens=65_536,
        supports_streaming=True,
        supports_structured_output=True,
        supports_tool_calling=True,
        supports_parallel_tool_calls=True,
        supports_vision=True,
        supports_reasoning_controls=True,
        verified=True,
        provider="gemini",
        model="gemini-2.5-flash",
        free_tier_eligible=True,
        supports_json_schema=True,
    ),
    ("gemini", "gemini-2.5-pro"): ModelCapabilities(
        context_window=2_097_152,
        max_output_tokens=65_536,
        supports_streaming=True,
        supports_structured_output=True,
        supports_tool_calling=True,
        supports_parallel_tool_calls=True,
        supports_vision=True,
        supports_reasoning_controls=True,
        verified=True,
        provider="gemini",
        model="gemini-2.5-pro",
        free_tier_eligible=True,
        supports_json_schema=True,
    ),
}


def register_gateway_model_capability(
    provider: str,
    model: str,
    profile: ModelCapabilities,
) -> None:
    """Register or update a provider-specific model capability entry."""
    key = ((provider or "").strip().lower(), (model or "").strip())
    with _LOCK:
        _CAPABILITIES[key] = ModelCapabilities(
            **{
                **profile.to_dict(),
                "provider": key[0],
                "model": key[1],
            }
        )


def is_model_free_tier_eligible(provider: str, model: str, cap: ModelCapabilities | None = None) -> bool:
    """Check whether a provider+model can execute under strict free-tier-only rules."""
    prov = (provider or "").strip().lower()
    mod = (model or "").strip()
    if prov == "openrouter":
        # Only explicit ':free' routes on OpenRouter are allowed in free-tier-only mode.
        return mod.endswith(":free")
    if cap is not None:
        return bool(cap.free_tier_eligible)
    resolved = get_gateway_model_capability(prov, mod)
    return bool(resolved.free_tier_eligible)


def get_gateway_model_capability(provider: str, model: str) -> ModelCapabilities:
    """Lookup provider+model capabilities, returning an explicitly unverified conservative default if unknown."""
    prov = (provider or "").strip().lower()
    mod = (model or "").strip()
    with _LOCK:
        if (prov, mod) in _CAPABILITIES:
            return _CAPABILITIES[(prov, mod)]
    return ModelCapabilities(
        context_window=32_768,
        max_output_tokens=4096,
        supports_streaming=True,
        supports_structured_output=(prov != "openrouter"),
        supports_tool_calling=False,
        supports_parallel_tool_calls=False,
        supports_vision=False,
        supports_reasoning_controls=False,
        verified=False,
        provider=prov,
        model=mod,
        free_tier_eligible=(mod.endswith(":free") if prov == "openrouter" else True),
    )


def list_gateway_capabilities() -> list[dict[str, Any]]:
    with _LOCK:
        return [cap.to_dict() for cap in _CAPABILITIES.values()]
