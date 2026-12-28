"""Shared provider-neutral LLM gateway package (Gemini + Groq + SambaNova + OpenRouter)."""

from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.providers.llm.capabilities import (
    ModelCapabilities,
    get_gateway_model_capability,
    is_model_free_tier_eligible,
    list_gateway_capabilities,
    register_gateway_model_capability,
)
from research_core.providers.llm.errors import (
    ClassifiedProviderError,
    ProviderErrorCategory,
    classify_http_failure,
    redact_secrets,
)
from research_core.providers.llm.gemini import GeminiProvider, create_research_provider
from research_core.providers.llm.groq import GroqProvider
from research_core.providers.llm.model_router import ModelSelection, RoleBasedModelRouter
from research_core.providers.llm.openrouter import OpenRouterProvider
from research_core.providers.llm.provider_health import (
    ProviderHealthTracker,
    ProviderUsageTracker,
    execute_with_retry,
)
from research_core.providers.llm.quota_manager import ProviderQuotaManager
from research_core.providers.llm.registry import ProviderRegistry, get_provider_registry
from research_core.providers.llm.routed_provider import RoutedLLMProvider, get_routed_llm_provider
from research_core.providers.llm.sambanova import SambaNovaProvider

__all__ = [
    "ClassifiedProviderError",
    "GeminiProvider",
    "GroqProvider",
    "LLMProvider",
    "LLMResponse",
    "ModelCapabilities",
    "ModelSelection",
    "OpenRouterProvider",
    "ProviderErrorCategory",
    "ProviderHealthTracker",
    "ProviderQuotaManager",
    "ProviderRegistry",
    "ProviderUsageTracker",
    "RoleBasedModelRouter",
    "RoutedLLMProvider",
    "SambaNovaProvider",
    "classify_http_failure",
    "create_research_provider",
    "execute_with_retry",
    "get_gateway_model_capability",
    "get_provider_registry",
    "get_routed_llm_provider",
    "is_model_free_tier_eligible",
    "list_gateway_capabilities",
    "redact_secrets",
    "register_gateway_model_capability",
]
