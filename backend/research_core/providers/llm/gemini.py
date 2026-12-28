
"""Google Gemini implementation of the host-neutral LLM interface."""

from __future__ import annotations

import copy
import logging
import os
import random
import re
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any
from uuid import uuid4

from research_core.exceptions import (
    ProviderConfigurationError,
    ProviderGenerationError,
)
from usage_tracking import record_gemini

from .base import LLMProvider, LLMResponse

logger = logging.getLogger(__name__)

_PACE_LOCKS_GUARD = threading.Lock()
_PACE_LOCKS: dict[str, threading.Lock] = {}
_LAST_REQUEST_BY_LANE: dict[str, float] = {}
_SEMAPHORE_GUARD = threading.Lock()
_LANE_SEMAPHORES: dict[tuple[str, int], threading.BoundedSemaphore] = {}
_MODEL_SEMAPHORES: dict[tuple[str, int], threading.BoundedSemaphore] = {}
_CLIENT_LOCK = threading.Lock()
_SHARED_CLIENTS: dict[tuple[str, str, str, str, int], Any] = {}
_HEALTH_LOCK = threading.Lock()
_MODEL_HEALTH: dict[str, dict[str, Any]] = {}


@dataclass(frozen=True)
class ModelCapabilities:
    """Verified capability profile for model selection and fallback validation."""

    streaming: bool = True
    structured_output: bool = True
    tool_calling: bool = True
    context_window: int = 128000
    verified: bool = False


_CAPABILITIES_LOCK = threading.Lock()
_MODEL_CAPABILITIES: dict[str, ModelCapabilities] = {
    "gemini-3.8-flash": ModelCapabilities(True, True, True, 1_048_576, True),
    "gemini-3.5-flash-lite": ModelCapabilities(True, True, True, 1_048_576, True),
    "gemini-2.5-flash": ModelCapabilities(True, True, True, 1_048_576, True),
    "gemini-2.5-flash-lite": ModelCapabilities(True, True, True, 1_048_576, True),
    "gemini-2.5-pro": ModelCapabilities(True, True, True, 2_097_152, True),
    "gemini-2.0-flash": ModelCapabilities(True, True, True, 1_048_576, True),
}


def register_model_capabilities(model: str, capabilities: ModelCapabilities) -> None:
    """Register capability guarantees for a configured model identifier."""
    with _CAPABILITIES_LOCK:
        _MODEL_CAPABILITIES[model.strip()] = capabilities


def get_model_capabilities(model: str) -> ModelCapabilities:
    key = (model or "").strip()
    with _CAPABILITIES_LOCK:
        if key in _MODEL_CAPABILITIES:
            return _MODEL_CAPABILITIES[key]
    return ModelCapabilities(
        streaming=True,
        structured_output=True,
        tool_calling=True,
        context_window=128000,
        verified=False,
    )


def verify_fallback_compatibility(
    model: str,
    *,
    require_streaming: bool = False,
    require_structured_output: bool = False,
    require_tool_calling: bool = False,
    min_context_window: int = 0,
) -> tuple[bool, str]:
    """Validate that a fallback model satisfies the workflow's technical requirements."""
    caps = get_model_capabilities(model)
    if require_streaming and not caps.streaming:
        return False, f"Model '{model}' does not support streaming"
    if require_structured_output and not caps.structured_output:
        return False, f"Model '{model}' does not support structured output schemas"
    if require_tool_calling and not caps.tool_calling:
        return False, f"Model '{model}' does not support tool calling"
    if min_context_window > 0 and caps.context_window < min_context_window:
        return False, f"Model '{model}' context window ({caps.context_window}) below required ({min_context_window})"
    return True, "ok"


def _get_model_semaphore(model: str, max_concurrency: int) -> threading.BoundedSemaphore:
    key = ((model or "default").strip(), max(1, int(max_concurrency)))
    with _SEMAPHORE_GUARD:
        sem = _MODEL_SEMAPHORES.get(key)
        if sem is None:
            sem = threading.BoundedSemaphore(key[1])
            _MODEL_SEMAPHORES[key] = sem
        return sem


def _circuit_entry(model: str) -> dict[str, Any]:
    entry = _MODEL_HEALTH.get(model)
    if entry is None:
        entry = {
            "model": model,
            "state": "closed",
            "consecutive_transient_failures": 0,
            "success_count": 0,
            "failure_count": 0,
            "last_error_classification": None,
            "last_latency_ms": None,
            "opened_until": 0.0,
        }
        _MODEL_HEALTH[model] = entry
    return entry


def is_model_circuit_available(model: str) -> bool:
    """Return False if the model circuit breaker is currently open within cooldown."""
    now = time.monotonic()
    with _HEALTH_LOCK:
        entry = _MODEL_HEALTH.get(model)
        if entry is None or entry["state"] == "closed":
            return True
        if entry["state"] == "open":
            if now >= entry["opened_until"]:
                entry["state"] = "half_open"
                return True
            return False
        return True


def record_model_success(model: str, latency_ms: float | None = None) -> None:
    with _HEALTH_LOCK:
        entry = _circuit_entry(model)
        entry["state"] = "closed"
        entry["consecutive_transient_failures"] = 0
        entry["success_count"] += 1
        entry["opened_until"] = 0.0
        if latency_ms is not None:
            entry["last_latency_ms"] = latency_ms


def record_model_transient_failure(
    model: str,
    classification: str,
    *,
    failure_threshold: int = 4,
    cooldown_seconds: float = 20.0,
) -> bool:
    """Record transient error; return True if circuit transitioned to open."""
    with _HEALTH_LOCK:
        entry = _circuit_entry(model)
        entry["failure_count"] += 1
        entry["last_error_classification"] = classification
        entry["consecutive_transient_failures"] += 1
        if entry["consecutive_transient_failures"] >= max(1, failure_threshold):
            entry["state"] = "open"
            entry["opened_until"] = time.monotonic() + max(1.0, cooldown_seconds)
            logger.warning(
                "Circuit breaker opened for model=%s failures=%d cooldown_s=%.1f",
                model,
                entry["consecutive_transient_failures"],
                cooldown_seconds,
            )
            return True
        return False


def record_model_quota_exhausted(model: str, cooldown_seconds: float) -> None:
    """Open the model's circuit at once until its daily quota resets.

    A daily-quota error will repeat on every call until the reset time Google
    gives, so waiting for several failures would only delay the fallback.
    """
    with _HEALTH_LOCK:
        entry = _circuit_entry(model)
        entry["failure_count"] += 1
        entry["consecutive_transient_failures"] += 1
        entry["last_error_classification"] = "daily_quota_exceeded"
        entry["state"] = "open"
        entry["opened_until"] = time.monotonic() + max(1.0, cooldown_seconds)
    logger.warning(
        "Daily quota used up for model=%s; skipping it for %.0f s", model, cooldown_seconds
    )


def get_provider_health_snapshot() -> dict[str, dict[str, Any]]:
    """Return thread-safe snapshot of tracked provider model health and circuit states."""
    now = time.monotonic()
    with _HEALTH_LOCK:
        snapshot: dict[str, dict[str, Any]] = {}
        for model, entry in _MODEL_HEALTH.items():
            caps = asdict(get_model_capabilities(model))
            cooldown_remaining = round(max(0.0, entry["opened_until"] - now), 2) if entry["state"] == "open" else 0.0
            snapshot[model] = {
                **entry,
                "cooldown_remaining_s": cooldown_remaining,
                "capabilities": caps,
            }
        return snapshot


def reset_provider_health() -> None:
    """Reset provider circuit-breaker and health state (intended for tests)."""
    with _HEALTH_LOCK:
        _MODEL_HEALTH.clear()


def _get_lane_lock(lane: str) -> threading.Lock:
    with _PACE_LOCKS_GUARD:
        lock = _PACE_LOCKS.get(lane)
        if lock is None:
            lock = threading.Lock()
            _PACE_LOCKS[lane] = lock
        return lock


def _get_lane_semaphore(lane: str, max_concurrency: int) -> threading.BoundedSemaphore:
    key = (lane, max(1, int(max_concurrency)))
    with _SEMAPHORE_GUARD:
        sem = _LANE_SEMAPHORES.get(key)
        if sem is None:
            sem = threading.BoundedSemaphore(key[1])
            _LANE_SEMAPHORES[key] = sem
        return sem


def reset_provider_rate_limiters() -> None:
    """Reset per-lane timestamps and semaphores (intended for testing)."""
    with _PACE_LOCKS_GUARD:
        _LAST_REQUEST_BY_LANE.clear()
        _PACE_LOCKS.clear()
    with _SEMAPHORE_GUARD:
        _LANE_SEMAPHORES.clear()
        _MODEL_SEMAPHORES.clear()


def clear_gemini_client_cache() -> None:
    """Clear pooled Gemini HTTP clients (intended for test isolation)."""
    with _CLIENT_LOCK:
        _SHARED_CLIENTS.clear()


def _get_or_create_shared_client(
    *,
    api_mode: str,
    api_key: str | None,
    project: str | None,
    location: str | None,
    timeout_seconds: float,
) -> Any:
    try:
        from google import genai
    except ImportError as exc:
        raise ProviderConfigurationError(
            "Install google-genai to use GeminiProvider: "
            "python -m pip install -r requirements.txt"
        ) from exc

    timeout_ms = max(1000, int(round(timeout_seconds * 1000)))
    cache_key = (
        api_mode,
        api_key or "",
        project or "",
        location or "",
        timeout_ms,
    )
    with _CLIENT_LOCK:
        cached = _SHARED_CLIENTS.get(cache_key)
        if cached is not None:
            return cached

        http_options = None
        try:
            from google.genai import types as genai_types

            retry_opts = None
            if hasattr(genai_types, "HttpRetryOptions"):
                try:
                    # Disable hidden SDK-level 429/5xx retries so failover happens immediately.
                    retry_opts = genai_types.HttpRetryOptions(attempts=1)
                except Exception:
                    retry_opts = None
            if retry_opts is not None:
                http_options = genai_types.HttpOptions(timeout=timeout_ms, retry_options=retry_opts)
            else:
                http_options = genai_types.HttpOptions(timeout=timeout_ms)
        except Exception:
            http_options = None

        if api_mode == "developer":
            try:
                client = (
                    genai.Client(api_key=api_key, http_options=http_options)
                    if http_options is not None
                    else genai.Client(api_key=api_key)
                )
            except TypeError:
                client = genai.Client(api_key=api_key)
        else:
            try:
                kwargs: dict[str, Any] = {
                    "enterprise": True,
                    "project": project,
                    "location": location,
                }
                if http_options is not None:
                    kwargs["http_options"] = http_options
                try:
                    client = genai.Client(**kwargs)
                except TypeError:
                    kwargs.pop("http_options", None)
                    client = genai.Client(**kwargs)
            except TypeError as exc:
                raise ProviderConfigurationError(
                    "The installed google-genai SDK does not support "
                    "enterprise mode. Upgrade it with: "
                    "python -m pip install --upgrade "
                    "'google-genai>=2.34.0'"
                ) from exc

        _SHARED_CLIENTS[cache_key] = client
        return client

_RETRYABLE_CODES = {408, 429, 500, 502, 503, 504}
_RETRYABLE_CLASSIFICATIONS = {
    "rate_limited",
    "transient_server_error",
    "network_or_dns_failure",
    "timeout",
}
_NON_FALLBACK_CLASSIFICATIONS = {
    "invalid_structured_output_schema",
    "invalid_model_request",
    "authentication_failed",
    "billing_blocked",
    "unsupported_model",
}

MAX_SCHEMA_OPTIONAL_PROPERTIES = 24
MAX_SCHEMA_UNION_BRANCHES = 8
MAX_SCHEMA_ENUM_VALUES = 32
MAX_SCHEMA_DEPTH = 8


def validate_gemini_schema_complexity(schema: dict[str, Any]) -> None:
    """Reject overly branchy JSON schemas locally before sending a remote Gemini request."""

    def _walk(node: Any, depth: int) -> None:
        if depth > MAX_SCHEMA_DEPTH:
            raise ValueError(
                f"Structured output schema exceeds maximum nesting depth ({depth} > {MAX_SCHEMA_DEPTH})."
            )
        if isinstance(node, list):
            for item in node:
                _walk(item, depth)
            return
        if not isinstance(node, dict):
            return

        props = node.get("properties")
        if isinstance(props, dict):
            required = set(node.get("required") or [])
            optional_count = sum(1 for key in props if key not in required)
            if optional_count > MAX_SCHEMA_OPTIONAL_PROPERTIES:
                raise ValueError(
                    f"Structured output object has too many optional properties ({optional_count} > {MAX_SCHEMA_OPTIONAL_PROPERTIES}), causing excessive constraint branching."
                )
            for child in props.values():
                _walk(child, depth + 1)

        for union_key in ("anyOf", "oneOf"):
            branches = node.get(union_key)
            if isinstance(branches, list):
                if len(branches) > MAX_SCHEMA_UNION_BRANCHES:
                    raise ValueError(
                        f"Structured output schema has too many {union_key} branches ({len(branches)} > {MAX_SCHEMA_UNION_BRANCHES})."
                    )
                for branch in branches:
                    _walk(branch, depth + 1)

        enum_values = node.get("enum")
        if isinstance(enum_values, list) and len(enum_values) > MAX_SCHEMA_ENUM_VALUES:
            raise ValueError(
                f"Structured output schema enum exceeds limit ({len(enum_values)} > {MAX_SCHEMA_ENUM_VALUES})."
            )

        if isinstance(node.get("items"), dict):
            _walk(node["items"], depth + 1)
        if isinstance(node.get("$defs"), dict):
            for definition in node["$defs"].values():
                _walk(definition, depth + 1)

    _walk(schema, 0)


def _usage_dict(response: Any) -> dict[str, Any] | None:
    usage = getattr(response, "usage_metadata", None)

    if usage is None:
        return None

    if isinstance(usage, dict):
        result = usage.copy()
    elif hasattr(usage, "model_dump"):
        result = usage.model_dump(exclude_none=True)
    elif hasattr(usage, "__dict__"):
        result = {
            key: value
            for key, value in vars(usage).items()
            if not key.startswith("_") and value is not None
        }
    else:
        return {"value": str(usage)}

    aliases = {
        "prompt_token_count": "input_tokens",
        "candidates_token_count": "output_tokens",
        "total_token_count": "total_tokens",
    }

    return {
        **result,
        **{
            destination: result[source]
            for source, destination in aliases.items()
            if source in result
        },
    }


def _to_gemini_schema(
    schema: Any,
    *,
    allow_additional_properties: bool = False,
) -> dict[str, Any]:
    """Convert a Pydantic model or JSON Schema to Gemini-compatible JSON Schema."""

    if hasattr(schema, "model_json_schema"):
        schema = schema.model_json_schema()
    elif hasattr(schema, "schema") and callable(schema.schema):
        schema = schema.schema()

    if not isinstance(schema, dict):
        raise TypeError(
            "response_schema must be a Pydantic model or JSON Schema object"
        )

    result = copy.deepcopy(schema)

    if not allow_additional_properties:

        def remove_unsupported(value: Any) -> Any:
            if isinstance(value, list):
                return [remove_unsupported(item) for item in value]

            if not isinstance(value, dict):
                return value

            cleaned = {}

            for key, item in value.items():
                # Keep additionalProperties=False.
                # Remove only truthy declarations unsupported by Developer API.
                if key == "additionalProperties" and item:
                    continue

                cleaned[key] = remove_unsupported(item)

            return cleaned

        result = remove_unsupported(result)

    return result


class GeminiProvider(LLMProvider):
    """Synchronous Gemini provider with retries, fallback, and native streaming."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        model: str | None = None,
        fallback_model: str | None = None,
        max_retries: int | None = None,
        request_interval: float | None = None,
        timeout_seconds: float | None = None,
        max_output_tokens: int | None = None,
        thinking_budget: int | None = None,
        system_instruction: str | None = None,
        lane: str = "research",
        max_concurrency: int | None = None,
        cb_failure_threshold: int | None = None,
        cb_cooldown_seconds: float | None = None,
        requires_tool_calling: bool = False,
        client: Any | None = None,
        health_tracker: Any | None = None,
        quota_manager: Any | None = None,
        usage_tracker: Any | None = None,
        sleep=time.sleep,
        api_mode: str | None = None,
        project: str | None = None,
        location: str | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")

        self.api_mode = (
            api_mode or os.getenv("GEMINI_API_MODE", "developer")
        ).strip().lower()

        if self.api_mode in {
            "vertex",
            "vertexai",
            "agent",
            "agent-platform",
            "enterprise",
        }:
            self.api_mode = "agent_platform"

        if self.api_mode in {
            "ai_studio",
            "google_ai_studio",
            "developer_api",
        }:
            self.api_mode = "developer"

        if self.api_mode not in {"developer", "agent_platform"}:
            raise ProviderConfigurationError(
                "GEMINI_API_MODE must be 'developer' or 'agent_platform'"
            )

        self.project = (
            project
            or os.getenv("GOOGLE_CLOUD_PROJECT")
            or os.getenv("GEMINI_VERTEX_PROJECT")
        )

        self.location = (
            location
            or os.getenv("GOOGLE_CLOUD_LOCATION")
            or os.getenv("GEMINI_VERTEX_LOCATION", "global")
        )

        self.model = model or os.getenv(
            "GEMINI_MODEL",
            "gemini-3.8-flash",
        )

        self.fallback_model = (
            fallback_model
            if fallback_model is not None
            else os.getenv("GEMINI_FALLBACK_MODEL", "")
        ).strip()

        self.max_retries = max(
            1,
            int(
                max_retries
                if max_retries is not None
                else os.getenv("GEMINI_MAX_RETRIES", "3")
            ),
        )

        self.request_interval = max(
            0.0,
            float(
                request_interval
                if request_interval is not None
                else os.getenv("GEMINI_MIN_REQUEST_INTERVAL", "13")
            ),
        )

        self.timeout_seconds = max(
            5.0,
            float(
                timeout_seconds
                if timeout_seconds is not None
                else os.getenv("LLM_TIMEOUT_SECONDS", "60")
            ),
        )
        self.max_output_tokens = max_output_tokens
        self.thinking_budget = thinking_budget
        self.system_instruction = system_instruction
        self.requires_tool_calling = requires_tool_calling
        self.lane = (lane or "research").strip().lower() or "research"
        default_conc = (
            os.getenv("FAST_CHAT_MAX_CONCURRENCY", "16")
            if self.lane == "fast_chat"
            else os.getenv("RESEARCH_MAX_CONCURRENCY", "4")
        )
        self.max_concurrency = max(
            1,
            int(max_concurrency if max_concurrency is not None else default_conc),
        )
        self.cb_failure_threshold = max(
            1,
            int(cb_failure_threshold if cb_failure_threshold is not None else os.getenv("PROVIDER_CB_FAILURE_THRESHOLD", "4")),
        )
        self.cb_cooldown_seconds = max(
            1.0,
            float(cb_cooldown_seconds if cb_cooldown_seconds is not None else os.getenv("PROVIDER_CB_COOLDOWN_SECONDS", "20")),
        )
        self.last_call_metrics: dict[str, Any] = {}
        self.health_tracker = health_tracker
        self.quota_manager = quota_manager
        self.usage_tracker = usage_tracker
        self._shared_client = client is None

        self._sleep = sleep
        client_started = time.perf_counter()

        if client is None:
            if self.api_mode == "developer" and not self.api_key:
                raise ProviderConfigurationError(
                    "GEMINI_API_KEY is required when "
                    "GEMINI_API_MODE=developer"
                )
            if self.api_mode != "developer" and not self.project:
                raise ProviderConfigurationError(
                    "GOOGLE_CLOUD_PROJECT is required when "
                    "GEMINI_API_MODE=agent_platform"
                )
            client = _get_or_create_shared_client(
                api_mode=self.api_mode,
                api_key=self.api_key,
                project=self.project,
                location=self.location,
                timeout_seconds=self.timeout_seconds,
            )

        self.client = client
        self.client_setup_ms = round((time.perf_counter() - client_started) * 1000.0, 3)

    @staticmethod
    def _status(error: Exception) -> int | None:
        for attr in ("status_code", "code"):
            try:
                value = getattr(error, attr, None)

                if value is not None:
                    return int(value)

            except (TypeError, ValueError):
                continue

        match = re.search(r"\b([1-5][0-9]{2})\b", str(error))

        return int(match.group(1)) if match else None

    @staticmethod
    def _is_schema_error(error: Exception, status: int | None) -> bool:
        text = str(error).lower()
        return (status == 400 or status is None) and any(
            token in text
            for token in (
                "too much branching",
                "constraint that has too much branching",
                "too many states",
                "specified schema produces",
                "response_schema",
                "response_json_schema",
                "invalid schema",
                "structured output",
                "optional properties",
                "schema exceeds",
            )
        )

    @staticmethod
    def _is_dns_or_network_error(error: Exception) -> bool:
        type_name = type(error).__name__.lower()
        text = str(error).lower()
        cause = getattr(error, "__cause__", None) or getattr(error, "__context__", None)
        cause_name = type(cause).__name__.lower() if cause else ""
        if any(
            token in text
            for token in (
                "getaddrinfo failed",
                "name or service not known",
                "nodename nor servname",
                "temporary failure in name resolution",
                "dns",
                "connection refused",
                "connection reset",
                "network is unreachable",
                "failed to establish a new connection",
            )
        ):
            return True
        if any(tok in type_name or tok in cause_name for tok in ("connecterror", "gaierror", "networkerror")):
            return True
        return isinstance(error, (ConnectionError, OSError)) and not isinstance(error, TimeoutError)

    @staticmethod
    def _is_timeout_error(error: Exception) -> bool:
        type_name = type(error).__name__.lower()
        text = str(error).lower()
        return isinstance(error, TimeoutError) or "timeout" in type_name or "timed out" in text

    @staticmethod
    def _failure_classification(
        error: Exception,
        status: int | None,
    ) -> str:
        text = str(error).lower()
        if status == 402 or any(
            tok in text
            for tok in (
                "payment required",
                "payment_method_required",
                "insufficient balance",
                "insufficient credits",
                "billing disabled",
                "billing not enabled",
            )
        ):
            return "billing_blocked"

        if GeminiProvider._daily_quota(error):
            return "daily_quota_exceeded"

        if status in (401, 403) or "api key not valid" in text:
            return "authentication_failed"

        if GeminiProvider._is_schema_error(error, status):
            return "invalid_structured_output_schema"

        if status == 429:
            return "rate_limited"

        if status in {408, 500, 502, 503, 504}:
            return "transient_server_error"

        if status == 404 or (
            ("model" in str(error).lower() or "not supported for generatecontent" in str(error).lower())
            and any(tok in str(error).lower() for tok in ("not found", "not supported", "unsupported model", "unknown model"))
        ):
            return "unsupported_model"

        if status is not None and 400 <= status < 500:
            return "invalid_model_request"

        if GeminiProvider._is_timeout_error(error):
            return "timeout"

        if GeminiProvider._is_dns_or_network_error(error):
            return "network_or_dns_failure"

        if any(tok in str(error).lower() for tok in ("empty response", "empty stream", "malformed", "invalid json")):
            return "malformed_model_response"

        if isinstance(error, ValueError):
            return "invalid_model_request"

        return "provider_client_failure"

    @staticmethod
    def _daily_quota(error: Exception) -> bool:
        error_text = str(error).lower()

        return any(
            token in error_text
            for token in (
                "requests per day limit exceeded",
                "perdayperproject",
                "generate_content_free_tier_requests_per_day",
                "daily quota",
            )
        )

    @staticmethod
    def _quota_reset_seconds(error: Exception) -> float:
        """Seconds until a used-up daily quota resets, from Google's error text.

        Reads `retryDelay: '71508s'` or `retry in 19h51m48.4s`. Falls back to
        GEMINI_QUOTA_COOLDOWN_SECONDS (default one hour); never above a day.
        """
        text = str(error)
        seconds: float | None = None
        match = re.search(r"""retryDelay['"]?\s*:\s*['"](\d+(?:\.\d+)?)s""", text)
        if match:
            seconds = float(match.group(1))
        else:
            match = re.search(
                r"retry in\s+(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+(?:\.\d+)?)s)?", text, re.IGNORECASE
            )
            if match and any(match.groups()):
                hours, minutes, secs = (float(part or 0) for part in match.groups())
                seconds = hours * 3600 + minutes * 60 + secs
        if not seconds:
            try:
                seconds = float(os.getenv("GEMINI_QUOTA_COOLDOWN_SECONDS", "3600"))
            except ValueError:
                seconds = 3600.0
        return min(max(seconds, 60.0), 86400.0)

    @staticmethod
    def _retry_after(error: Exception) -> float | None:
        error_text = str(error)

        match = re.search(
            r"""retryDelay['"]?\s*:\s*['"](\d+(?:\.\d+)?)s""",
            error_text,
        )

        if not match:
            match = re.search(
                r"retry in\s+(\d+(?:\.\d+)?)s",
                error_text,
                re.IGNORECASE,
            )

        return (
            min(max(float(match.group(1)), 1.0), 120.0)
            if match
            else None
        )

    def _pace(self) -> None:
        if self.request_interval <= 0:
            return

        lane_lock = _get_lane_lock(self.lane)
        with lane_lock:
            last_req = _LAST_REQUEST_BY_LANE.get(self.lane, 0.0)
            wait = self.request_interval - (time.monotonic() - last_req)
            if wait > 0:
                self._sleep(wait)
            _LAST_REQUEST_BY_LANE[self.lane] = time.monotonic()

    @staticmethod
    def _supports_thinking_config(model: str) -> bool:
        m = (model or "").strip().lower()
        return not ("flash-lite" in m or m.startswith("gemini-2.0-"))

    def _generate_one(
        self,
        contents: Any,
        model: str,
        temperature: float,
        response_mime_type: str | None,
        response_schema: Any | None,
        max_output_tokens: int | None = None,
    ) -> tuple[Any, int]:
        compiled_schema: dict[str, Any] | None = None
        if response_schema is not None:
            compiled_schema = _to_gemini_schema(
                response_schema,
                allow_additional_properties=self.api_mode == "agent_platform",
            )
            validate_gemini_schema_complexity(compiled_schema)

        last_error: Exception | None = None
        effective_max_tokens = max_output_tokens if max_output_tokens is not None else self.max_output_tokens

        for attempt in range(1, self.max_retries + 1):
            try:
                self._pace()

                config: dict[str, Any] = {
                    "temperature": temperature,
                }

                if effective_max_tokens is not None:
                    config["max_output_tokens"] = effective_max_tokens

                if self.thinking_budget is not None and self._supports_thinking_config(model):
                    config["thinking_config"] = {"thinking_budget": self.thinking_budget}

                if self.system_instruction:
                    config["system_instruction"] = self.system_instruction

                if response_mime_type:
                    config["response_mime_type"] = response_mime_type

                if compiled_schema is not None:
                    config["response_json_schema"] = compiled_schema

                return (
                    self._call_with_concurrency(
                        lambda: self.client.models.generate_content(
                            model=model,
                            contents=contents,
                            config=config,
                        ),
                        model=model,
                    ),
                    attempt - 1,
                )

            except Exception as exc:
                last_error = exc
                status = self._status(exc)
                if (
                    "thinking_config" in config
                    and (status == 400 or status is None)
                    and "thinking" in str(exc).lower()
                ):
                    config.pop("thinking_config", None)
                    try:
                        return (
                            self._call_with_concurrency(
                                lambda: self.client.models.generate_content(
                                    model=model,
                                    contents=contents,
                                    config=config,
                                ),
                                model=model,
                            ),
                            attempt - 1,
                        )
                    except Exception as retry_exc:  # noqa: BLE001
                        last_error = retry_exc
                        status = self._status(retry_exc)
                        exc = retry_exc
                classification = self._failure_classification(exc, status)
                is_retryable = classification in _RETRYABLE_CLASSIFICATIONS

                # Never sleep inside the request path on rate limits or quota exhaustion; fail over immediately.
                if (
                    classification in {"rate_limited", "daily_quota_exceeded", "billing_blocked", "authentication_failed"}
                    or not is_retryable
                    or attempt == self.max_retries
                ):
                    break

                base_delay = self._retry_after(exc) or min(2 ** attempt, 30)
                delay = round(base_delay * random.uniform(0.75, 1.25), 2)

                logger.warning(
                    "Gemini transient failure for model %s classification=%s "
                    "(attempt %d/%d); retrying in %.2fs",
                    model,
                    classification,
                    attempt,
                    self.max_retries,
                    delay,
                )

                self._sleep(delay)

        assert last_error is not None
        raise last_error

    def _circuit_key(self, model_name: str) -> str:
        return model_name if self._shared_client else f"{model_name}#{id(self.client)}"

    def _candidate_models(
        self,
        primary_override: str | None,
        *,
        require_streaming: bool,
        require_structured_output: bool,
        require_tool_calling: bool,
    ) -> list[str]:
        candidates = [primary_override or self.model]
        if self.fallback_model and self.fallback_model not in candidates:
            compatible, reason = verify_fallback_compatibility(
                self.fallback_model,
                require_streaming=require_streaming,
                require_structured_output=require_structured_output,
                require_tool_calling=require_tool_calling,
            )
            if compatible:
                candidates.append(self.fallback_model)
            else:
                logger.warning(
                    "Skipping incompatible fallback_model=%s reason=%s",
                    self.fallback_model,
                    reason,
                )
        healthy = [m for m in candidates if is_model_circuit_available(self._circuit_key(m))]
        if not healthy:
            raise ProviderGenerationError(
                "Provider circuit breaker is open after repeated transient failures",
                diagnostics={
                    "selected_model": candidates[0],
                    "fallback_model": self.fallback_model or None,
                    "provider_error_classification": "circuit_breaker_open",
                    "retryable": True,
                },
            )
        return healthy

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
        models = self._candidate_models(
            model,
            require_streaming=False,
            require_structured_output=response_schema is not None,
            require_tool_calling=(
                self.requires_tool_calling if requires_tool_calling is None else requires_tool_calling
            ),
        )

        correlation_id = str(uuid4())
        started_at = time.perf_counter()

        logger.info(
            "Gemini generation started correlation_id=%s "
            "selected_model=%s fallback_model=%s structured_output=%s",
            correlation_id,
            models[0],
            self.fallback_model or "none",
            response_schema is not None,
        )

        last_error: Exception | None = None
        last_diagnostics: dict[str, Any] = {}

        for selected in models:
            try:
                response, retries_used = self._generate_one(
                    prompt,
                    selected,
                    temperature,
                    response_mime_type,
                    response_schema,
                    max_output_tokens=max_output_tokens,
                )

                # Before the empty check: an empty answer still used tokens.
                record_gemini(response, selected, step=self.lane)

                response_text = getattr(response, "text", None)

                if not response_text:
                    raise ValueError("Gemini returned an empty response")

                usage = _usage_dict(response)
                latency_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
                record_model_success(self._circuit_key(selected), latency_ms)
                if self.health_tracker is not None:
                    self.health_tracker.record_success("gemini", latency_ms, model=selected)
                if self.quota_manager is not None:
                    self.quota_manager.record_request(
                        "gemini", selected, tokens=int((usage or {}).get("total_tokens") or 0)
                    )
                if self.usage_tracker is not None:
                    self.usage_tracker.record(
                        provider="gemini", model=selected, usage=usage, latency_ms=latency_ms
                    )
                self.last_call_metrics = {
                    "model": selected,
                    "llm_latency_ms": latency_ms,
                    "ttft_ms": latency_ms,
                    "retry_count": retries_used,
                    "input_tokens": int((usage or {}).get("input_tokens") or 0),
                    "output_tokens": int((usage or {}).get("output_tokens") or 0),
                    "streaming": False,
                }
                logger.info(
                    "Gemini generation completed correlation_id=%s model=%s latency_ms=%.2f retries=%d",
                    correlation_id,
                    selected,
                    latency_ms,
                    retries_used,
                )

                return LLMResponse(
                    text=response_text,
                    model=selected,
                    provider="gemini",
                    usage=usage,
                    raw_response=response,
                )

            except Exception as exc:
                from research_core.providers.llm.errors import parse_reset_info

                last_error = exc
                status = self._status(exc)
                classification = self._failure_classification(exc, status)
                retryable = classification in _RETRYABLE_CLASSIFICATIONS
                raw_delay, is_auth_reset = parse_reset_info(None, str(exc))
                if classification == "daily_quota_exceeded":
                    eff_cd = raw_delay if raw_delay is not None else self._quota_reset_seconds(exc)
                    record_model_quota_exhausted(self._circuit_key(selected), eff_cd)
                    if self.health_tracker is not None:
                        self.health_tracker.record_failure(
                            "gemini",
                            "quota_exhausted",
                            model=selected,
                            limit_scope="daily",
                            cooldown_seconds=eff_cd,
                            reset_is_authoritative=is_auth_reset,
                        )
                    if self.quota_manager is not None:
                        self.quota_manager.mark_exhausted(
                            "gemini",
                            selected,
                            cooldown_seconds=eff_cd,
                            reason="daily_quota_exceeded",
                            limit_scope="daily",
                            reset_is_authoritative=is_auth_reset,
                        )
                elif classification == "billing_blocked":
                    eff_cd = raw_delay if raw_delay is not None else 3600.0
                    record_model_transient_failure(
                        self._circuit_key(selected),
                        classification,
                        failure_threshold=1,
                        cooldown_seconds=eff_cd,
                    )
                    if self.health_tracker is not None:
                        self.health_tracker.record_failure(
                            "gemini",
                            "billing_blocked",
                            model=selected,
                            limit_scope="billing",
                            cooldown_seconds=eff_cd,
                            reset_is_authoritative=is_auth_reset,
                        )
                elif classification == "authentication_failed":
                    record_model_transient_failure(
                        self._circuit_key(selected),
                        classification,
                        failure_threshold=1,
                        cooldown_seconds=3600.0,
                    )
                    if self.health_tracker is not None:
                        self.health_tracker.record_failure(
                            "gemini",
                            "authentication_failed",
                            model=selected,
                            limit_scope="auth",
                            cooldown_seconds=3600.0,
                        )
                elif classification in _RETRYABLE_CLASSIFICATIONS:
                    record_model_transient_failure(
                        self._circuit_key(selected),
                        classification,
                        failure_threshold=self.cb_failure_threshold,
                        cooldown_seconds=raw_delay if raw_delay is not None else self.cb_cooldown_seconds,
                    )
                    if self.health_tracker is not None:
                        self.health_tracker.record_failure(
                            "gemini",
                            "rate_limited" if classification == "rate_limited" else "provider_unavailable",
                            model=selected,
                            limit_scope="short_term" if classification == "rate_limited" else "transient",
                            cooldown_seconds=raw_delay,
                            reset_is_authoritative=is_auth_reset,
                        )
                    if self.quota_manager is not None and classification == "rate_limited":
                        self.quota_manager.mark_exhausted(
                            "gemini",
                            selected,
                            cooldown_seconds=raw_delay if raw_delay is not None else 15.0,
                            reason="rate_limited",
                            limit_scope="short_term",
                            reset_is_authoritative=is_auth_reset,
                        )
                if self.usage_tracker is not None:
                    self.usage_tracker.record(
                        provider="gemini",
                        model=selected,
                        latency_ms=round((time.perf_counter() - started_at) * 1000.0, 2),
                        error_category=classification,
                    )

                last_diagnostics = {
                    "correlation_id": correlation_id,
                    "selected_model": selected,
                    "fallback_model": self.fallback_model or None,
                    "failure_category": type(exc).__name__,
                    "failure_message": str(exc)[:1500],
                    "http_status": status,
                    "provider_error_classification": classification,
                    "retryable": retryable,
                    "endpoint_host": "generativelanguage.googleapis.com" if classification == "network_or_dns_failure" else None,
                    "structured_output": response_schema is not None,
                    "response_mime_type": response_mime_type,
                }

                logger.exception(
                    "Gemini generation failed "
                    "correlation_id=%s model=%s "
                    "exception_type=%s classification=%s retryable=%s",
                    correlation_id,
                    selected,
                    type(exc).__name__,
                    classification,
                    retryable,
                )

                if classification in _NON_FALLBACK_CLASSIFICATIONS:
                    break

        raise ProviderGenerationError(
            "Gemini generation failed for configured models "
            f"({type(last_error).__name__})",
            diagnostics=last_diagnostics,
        ) from last_error

    def _call_with_concurrency(self, fn, *, model: str | None = None):
        lane_sem = _get_lane_semaphore(self.lane, self.max_concurrency)
        model_sem = _get_model_semaphore(model or self.model, self.max_concurrency)
        with lane_sem:
            with model_sem:
                return fn()

    def _stream_one(
        self,
        contents: Any,
        model: str,
        temperature: float,
        max_output_tokens: int | None = None,
    ):
        """
        Stream native Gemini response chunks.

        Retries are allowed only before the first text chunk.
        Retrying after partial output could duplicate generated text.
        """
        last_error: Exception | None = None
        effective_max_tokens = max_output_tokens if max_output_tokens is not None else self.max_output_tokens

        for attempt in range(1, self.max_retries + 1):
            received_text = False

            try:
                self._pace()

                config: dict[str, Any] = {
                    "temperature": temperature,
                }
                if effective_max_tokens is not None:
                    config["max_output_tokens"] = effective_max_tokens
                if self.thinking_budget is not None and self._supports_thinking_config(model):
                    config["thinking_config"] = {"thinking_budget": self.thinking_budget}
                if self.system_instruction:
                    config["system_instruction"] = self.system_instruction

                lane_sem = _get_lane_semaphore(self.lane, self.max_concurrency)
                model_sem = _get_model_semaphore(model, self.max_concurrency)
                last_usage: dict[str, Any] | None = None
                last_usage_chunk: Any = None
                try:
                    with lane_sem:
                        with model_sem:
                            stream = self.client.models.generate_content_stream(
                                model=model,
                                contents=contents,
                                config=config,
                            )
                            for chunk in stream:
                                chunk_usage = _usage_dict(chunk)
                                if chunk_usage:
                                    last_usage = chunk_usage
                                    last_usage_chunk = chunk
                                chunk_text = getattr(chunk, "text", None)

                                if not chunk_text:
                                    continue

                                received_text = True
                                yield chunk_text
                finally:
                    # Also when the reader stops early: those tokens were used.
                    record_gemini(last_usage_chunk, model, step=self.lane)

                if last_usage:
                    self.last_call_metrics["input_tokens"] = int(last_usage.get("input_tokens") or 0)
                    self.last_call_metrics["output_tokens"] = int(last_usage.get("output_tokens") or 0)
                self.last_call_metrics["retry_count"] = attempt - 1
                return

            except Exception as exc:
                last_error = exc

                if received_text:
                    raise ProviderGenerationError(
                        "Gemini streaming failed after partial output "
                        f"({type(exc).__name__})"
                    ) from exc

                status = self._status(exc)
                if (
                    "thinking_config" in config
                    and (status == 400 or status is None)
                    and "thinking" in str(exc).lower()
                ):
                    config.pop("thinking_config", None)
                    continue
                classification = self._failure_classification(exc, status)
                is_retryable = classification in _RETRYABLE_CLASSIFICATIONS

                # Never sleep inside the request path on rate limits or quota exhaustion; fail over immediately.
                if (
                    classification in {"rate_limited", "daily_quota_exceeded", "billing_blocked", "authentication_failed"}
                    or not is_retryable
                    or attempt == self.max_retries
                ):
                    break

                base_delay = self._retry_after(exc) or min(2 ** attempt, 30)
                delay = round(base_delay * random.uniform(0.75, 1.25), 2)

                logger.warning(
                    "Gemini stream transient failure for model %s classification=%s "
                    "(attempt %d/%d); retrying in %.2fs",
                    model,
                    classification,
                    attempt,
                    self.max_retries,
                    delay,
                )

                self._sleep(delay)

        if last_error is not None:
            raise last_error

    def generate_stream(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_output_tokens: int | None = None,
    ):
        """
        Generate native Gemini text chunks.

        The fallback model is used only if the primary model fails
        before returning any text.
        """
        models = self._candidate_models(
            model,
            require_streaming=True,
            require_structured_output=False,
            require_tool_calling=False,
        )

        correlation_id = str(uuid4())
        last_error: Exception | None = None
        last_diagnostics: dict[str, Any] = {}
        started_at = time.perf_counter()

        for selected_model in models:
            received_text = False
            first_token_ms: float | None = None
            self.last_call_metrics = {
                "model": selected_model,
                "input_tokens": 0,
                "output_tokens": 0,
                "retry_count": 0,
                "streaming": True,
            }

            try:
                logger.info(
                    "Gemini streaming started "
                    "correlation_id=%s model=%s",
                    correlation_id,
                    selected_model,
                )

                for chunk_text in self._stream_one(
                    prompt,
                    selected_model,
                    temperature,
                    max_output_tokens=max_output_tokens,
                ):
                    if not received_text:
                        first_token_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
                        self.last_call_metrics["ttft_ms"] = first_token_ms
                    received_text = True
                    yield chunk_text

                if not received_text:
                    raise ValueError("Gemini returned an empty stream")

                total_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
                self.last_call_metrics["llm_latency_ms"] = total_ms
                record_model_success(self._circuit_key(selected_model), total_ms)
                logger.info(
                    "Gemini streaming completed correlation_id=%s model=%s ttft_ms=%.2f latency_ms=%.2f",
                    correlation_id,
                    selected_model,
                    first_token_ms or total_ms,
                    total_ms,
                )
                return

            except Exception as exc:
                last_error = exc

                status = self._status(exc)
                classification = self._failure_classification(
                    exc,
                    status,
                )
                retryable = classification in _RETRYABLE_CLASSIFICATIONS
                if classification == "daily_quota_exceeded":
                    record_model_quota_exhausted(self._circuit_key(selected_model), self._quota_reset_seconds(exc))
                elif classification in _RETRYABLE_CLASSIFICATIONS:
                    record_model_transient_failure(
                        self._circuit_key(selected_model),
                        classification,
                        failure_threshold=self.cb_failure_threshold,
                        cooldown_seconds=self.cb_cooldown_seconds,
                    )

                last_diagnostics = {
                    "correlation_id": correlation_id,
                    "selected_model": selected_model,
                    "fallback_model": self.fallback_model or None,
                    "failure_category": type(exc).__name__,
                    "failure_message": str(exc)[:1500],
                    "http_status": status,
                    "provider_error_classification": classification,
                    "retryable": retryable,
                    "endpoint_host": "generativelanguage.googleapis.com" if classification == "network_or_dns_failure" else None,
                    "streaming": True,
                }

                logger.exception(
                    "Gemini streaming failed "
                    "correlation_id=%s model=%s classification=%s retryable=%s",
                    correlation_id,
                    selected_model,
                    classification,
                    retryable,
                )

                # Do not switch models after sending partial output or on deterministic schema/auth errors.
                if received_text or classification in _NON_FALLBACK_CLASSIFICATIONS:
                    break

        raise ProviderGenerationError(
            "Gemini streaming failed for configured models "
            f"({type(last_error).__name__ if last_error else 'unknown'})",
            diagnostics=last_diagnostics,
        ) from last_error

    def upload_document(self, path: str) -> Any:
        try:
            return self.client.files.upload(file=path)

        except Exception as exc:
            raise ProviderGenerationError(
                f"Gemini document upload failed ({type(exc).__name__})"
            ) from exc

    def delete_document(self, document: Any) -> None:
        name = getattr(document, "name", None)

        if name:
            try:
                self.client.files.delete(name=name)

            except Exception as exc:
                logger.warning(
                    "Gemini remote document cleanup failed (%s)",
                    type(exc).__name__,
                )


def create_research_provider(
    *,
    model_override: str | None = None,
    fallback_override: str | None = None,
    reasoning: bool = False,
    requires_tool_calling: bool = False,
) -> GeminiProvider:
    """Create or reuse a pooled GeminiProvider configured for research workflows."""
    from research_core.config import PlatformSettings
    from research_core.providers.llm.gemini_with_backup import GeminiWithBackupProvider

    llm = PlatformSettings.from_env().llm
    selected_model = model_override or (
        llm.effective_reasoning_model if reasoning else llm.effective_research_model
    )
    selected_fallback = (
        fallback_override
        if fallback_override is not None
        else (
            llm.effective_reasoning_fallback_model
            if reasoning
            else llm.effective_research_fallback_model
        )
    )
    return GeminiWithBackupProvider(
        model=selected_model,
        fallback_model=selected_fallback,
        max_retries=llm.max_retries,
        request_interval=llm.min_request_interval,
        timeout_seconds=llm.timeout_seconds,
        lane="reasoning" if reasoning else "research",
        max_concurrency=llm.research_max_concurrency,
        cb_failure_threshold=llm.provider_cb_failure_threshold,
        cb_cooldown_seconds=llm.provider_cb_cooldown_seconds,
        requires_tool_calling=requires_tool_calling,
    )
