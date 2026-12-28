"""Shared OpenAI-compatible HTTP client base for Groq, SambaNova, and OpenRouter providers."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Iterator

import httpx

from research_core.exceptions import ProviderConfigurationError
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.providers.llm.capabilities import get_gateway_model_capability
from research_core.providers.llm.errors import (
    ClassifiedProviderError,
    classify_http_failure,
    redact_secrets,
)
from research_core.providers.llm.provider_health import (
    ProviderHealthTracker,
    ProviderUsageTracker,
    execute_with_retry,
)
from research_core.providers.llm.quota_manager import ProviderQuotaManager
from usage_tracking import record_chat_completion

logger = logging.getLogger(__name__)


def _schema_dict(response_schema: Any) -> dict[str, Any] | None:
    if response_schema is None:
        return None
    if isinstance(response_schema, dict):
        return response_schema
    model_json_schema = getattr(response_schema, "model_json_schema", None)
    if callable(model_json_schema):
        return model_json_schema()
    return None


def _normalize_messages(prompt: str | list[Any], system_instruction: str = "") -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})
    if isinstance(prompt, str):
        messages.append({"role": "user", "content": prompt})
        return messages
    if isinstance(prompt, list):
        # Support message dicts or multipart lists gracefully without sending binary bytes blindly.
        text_parts: list[str] = []
        for item in prompt:
            if isinstance(item, dict) and "role" in item and "content" in item:
                messages.append(item)
            elif isinstance(item, str):
                text_parts.append(item)
            elif isinstance(item, (bytes, bytearray)):
                raise ClassifiedProviderError(
                    "Raw binary PDF bytes must be pre-extracted to text chunks before OpenAI-compatible inference.",
                    category="unsupported_feature",
                    provider="openai_compatible",
                    http_status=400,
                    retryable=False,
                )
            else:
                text_parts.append(str(item))
        if text_parts:
            messages.append({"role": "user", "content": "\n\n".join(text_parts)})
        return messages or [{"role": "user", "content": ""}]
    messages.append({"role": "user", "content": str(prompt)})
    return messages


class OpenAICompatibleProvider(LLMProvider):
    """Base OpenAI-compatible chat-completions adapter with capability & quota enforcement."""

    provider_name: str = "openai_compatible"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout_seconds: float = 90.0,
        max_retries: int = 2,
        max_output_tokens: int | None = None,
        max_concurrent_requests: int = 2,
        system_instruction: str = "",
        extra_headers: dict[str, str] | None = None,
        quota_manager: ProviderQuotaManager | None = None,
        health_tracker: ProviderHealthTracker | None = None,
        usage_tracker: ProviderUsageTracker | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not (api_key or "").strip():
            raise ProviderConfigurationError(f"{self.provider_name} API key is not configured.")
        if not (model or "").strip():
            raise ProviderConfigurationError(f"{self.provider_name} model identifier is not configured.")
        self._api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.model = model.strip()
        self.timeout_seconds = max(5.0, float(timeout_seconds))
        self.max_retries = max(0, int(max_retries))
        self.max_output_tokens = max_output_tokens
        self.max_concurrent_requests = max(1, int(max_concurrent_requests))
        self.system_instruction = system_instruction
        self.extra_headers = dict(extra_headers or {})
        self.quota_manager = quota_manager
        self.health_tracker = health_tracker
        self.usage_tracker = usage_tracker
        self._client = http_client
        self.last_call_metrics: dict[str, Any] = {}

    def _headers(self) -> dict[str, str]:
        hdrs = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        hdrs.update(self.extra_headers)
        return hdrs

    def _endpoint(self) -> str:
        return f"{self.base_url}/chat/completions"

    def _build_client(self) -> httpx.Client:
        if self._client is not None:
            return self._client
        return httpx.Client(timeout=self.timeout_seconds)

    def _build_payload(
        self,
        prompt: str | list[Any],
        *,
        model: str | None,
        temperature: float,
        response_mime_type: str | None,
        response_schema: Any | None,
        tools: list[dict[str, Any]] | None,
        parallel_tool_calls: bool | None,
        stream: bool,
        max_tokens: int | None,
    ) -> tuple[str, dict[str, Any]]:
        selected_model = (model or self.model).strip()
        caps = get_gateway_model_capability(self.provider_name, selected_model)

        if stream and not caps.supports_streaming:
            raise ClassifiedProviderError(
                f"{self.provider_name} model '{selected_model}' does not support streaming.",
                category="unsupported_feature",
                provider=self.provider_name,
                model=selected_model,
                retryable=False,
            )

        payload: dict[str, Any] = {
            "model": selected_model,
            "messages": _normalize_messages(prompt, self.system_instruction),
            "temperature": temperature,
            "stream": stream,
        }
        eff_max = max_tokens if max_tokens is not None else self.max_output_tokens
        if eff_max is not None:
            payload["max_tokens"] = eff_max

        if tools:
            if not caps.supports_tool_calling:
                raise ClassifiedProviderError(
                    f"{self.provider_name} model '{selected_model}' does not support tool calling.",
                    category="unsupported_feature",
                    provider=self.provider_name,
                    model=selected_model,
                    retryable=False,
                )
            payload["tools"] = tools
            if parallel_tool_calls is not None:
                if parallel_tool_calls and not caps.supports_parallel_tool_calls:
                    payload["parallel_tool_calls"] = False
                else:
                    payload["parallel_tool_calls"] = bool(parallel_tool_calls)
            elif not caps.supports_parallel_tool_calls:
                payload["parallel_tool_calls"] = False

        if response_schema is not None or response_mime_type == "application/json":
            if not caps.supports_structured_output:
                raise ClassifiedProviderError(
                    f"{self.provider_name} model '{selected_model}' does not support structured JSON output.",
                    category="unsupported_feature",
                    provider=self.provider_name,
                    model=selected_model,
                    retryable=False,
                )
            schema_obj = _schema_dict(response_schema)
            if schema_obj is not None and caps.supports_json_schema:
                schema_name = getattr(response_schema, "__name__", None) or schema_obj.get("title") or "structured_response"
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": str(schema_name)[:64],
                        "schema": schema_obj,
                        "strict": False,
                    },
                }
            else:
                payload["response_format"] = {"type": "json_object"}

        if stream:
            payload["stream_options"] = {"include_usage": True}

        return selected_model, payload

    def generate(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
        tools: list[dict[str, Any]] | None = None,
        parallel_tool_calls: bool | None = None,
        max_output_tokens: int | None = None,
        role: str | None = None,
    ) -> LLMResponse:
        selected_model, payload = self._build_payload(
            prompt,
            model=model,
            temperature=temperature,
            response_mime_type=response_mime_type,
            response_schema=response_schema,
            tools=tools,
            parallel_tool_calls=parallel_tool_calls,
            stream=False,
            max_tokens=max_output_tokens,
        )
        try:
            return self._execute_sync(selected_model, payload, role=role)
        except ClassifiedProviderError as exc:
            if (
                exc.category in {"malformed_structured_output", "unsupported_feature", "invalid_request"}
                and isinstance(payload.get("response_format"), dict)
                and payload["response_format"].get("type") == "json_schema"
            ):
                json_mode_payload = dict(payload)
                json_mode_payload["response_format"] = {"type": "json_object"}
                logger.warning(
                    "structured_output_fallback provider=%s model=%s from=json_schema to=json_object category=%s",
                    self.provider_name,
                    selected_model,
                    exc.category,
                )
                return self._execute_sync(selected_model, json_mode_payload, role=role)
            if exc.category == "malformed_structured_output" and "response_format" in payload:
                relaxed_payload = dict(payload)
                relaxed_payload.pop("response_format", None)
                msgs = list(relaxed_payload.get("messages") or [])
                relaxed_payload["messages"] = msgs + [
                    {
                        "role": "system",
                        "content": "Return ONLY a single valid JSON object matching the requested schema. No commentary outside JSON.",
                    }
                ]
                return self._execute_sync(selected_model, relaxed_payload, role=role)
            raise

    def _execute_sync(
        self,
        selected_model: str,
        payload: dict[str, Any],
        *,
        role: str | None = None,
    ) -> LLMResponse:
        acquired = True
        if self.quota_manager is not None:
            acquired = self.quota_manager.acquire_slot(
                self.provider_name, max_concurrent=self.max_concurrent_requests
            )
            if not acquired:
                raise ClassifiedProviderError(
                    f"{self.provider_name} concurrency limit reached; request timed out waiting for slot.",
                    category="rate_limited",
                    provider=self.provider_name,
                    model=selected_model,
                    http_status=429,
                    retryable=True,
                )

        try:
            def _do_once() -> LLMResponse:
                t0 = time.perf_counter()
                own_client = self._client is None
                client = self._build_client()
                try:
                    resp = client.post(self._endpoint(), headers=self._headers(), json=payload)
                except httpx.TimeoutException as exc:
                    err = ClassifiedProviderError(
                        f"{self.provider_name} request timed out after {self.timeout_seconds}s.",
                        category="provider_timeout",
                        provider=self.provider_name,
                        model=selected_model,
                        http_status=504,
                        retryable=True,
                    )
                    self._record_failure(selected_model, err, latency_ms=(time.perf_counter() - t0) * 1000.0, role=role)
                    raise err from exc
                except httpx.RequestError as exc:
                    err = ClassifiedProviderError(
                        f"{self.provider_name} connection error: {redact_secrets(type(exc).__name__)}",
                        category="connection_error",
                        provider=self.provider_name,
                        model=selected_model,
                        retryable=True,
                    )
                    self._record_failure(selected_model, err, latency_ms=(time.perf_counter() - t0) * 1000.0, role=role)
                    raise err from exc
                finally:
                    if own_client:
                        client.close()

                latency_ms = (time.perf_counter() - t0) * 1000.0
                if resp.status_code >= 400:
                    err = classify_http_failure(
                        provider=self.provider_name,
                        model=selected_model,
                        http_status=resp.status_code,
                        body_text=resp.text,
                        headers=dict(resp.headers),
                    )
                    self._record_failure(selected_model, err, latency_ms=latency_ms, role=role)
                    raise err

                data = resp.json()
                choices = data.get("choices") or []
                msg = (choices[0].get("message") if choices else None) or {}
                text = str(msg.get("content") or "")
                usage = data.get("usage") or {}
                if not text and not msg.get("tool_calls"):
                    err = ClassifiedProviderError(
                        f"{self.provider_name} returned empty completion.",
                        category="malformed_structured_output",
                        provider=self.provider_name,
                        model=selected_model,
                        retryable=True,
                    )
                    self._record_failure(selected_model, err, latency_ms=latency_ms, role=role)
                    raise err

                self._record_success(
                    selected_model,
                    usage=usage,
                    latency_ms=latency_ms,
                    headers=dict(resp.headers),
                    role=role,
                )
                return LLMResponse(
                    text=text,
                    model=str(data.get("model") or selected_model),
                    provider=self.provider_name,
                    usage=usage,
                    raw_response=data,
                )

            return execute_with_retry(_do_once, max_retries=self.max_retries)
        finally:
            if acquired and self.quota_manager is not None:
                self.quota_manager.release_slot(self.provider_name)

    def generate_stream(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
        tools: list[dict[str, Any]] | None = None,
        parallel_tool_calls: bool | None = None,
        max_output_tokens: int | None = None,
        role: str | None = None,
    ) -> Iterator[str]:
        selected_model, payload = self._build_payload(
            prompt,
            model=model,
            temperature=temperature,
            response_mime_type=response_mime_type,
            response_schema=response_schema,
            tools=tools,
            parallel_tool_calls=parallel_tool_calls,
            stream=True,
            max_tokens=max_output_tokens,
        )
        acquired = True
        if self.quota_manager is not None:
            acquired = self.quota_manager.acquire_slot(
                self.provider_name, max_concurrent=self.max_concurrent_requests
            )
            if not acquired:
                raise ClassifiedProviderError(
                    f"{self.provider_name} concurrency limit reached.",
                    category="rate_limited",
                    provider=self.provider_name,
                    model=selected_model,
                    http_status=429,
                    retryable=True,
                )

        t0 = time.perf_counter()
        own_client = self._client is None
        client = self._build_client()
        usage: dict[str, Any] = {}
        received = False
        try:
            with client.stream("POST", self._endpoint(), headers=self._headers(), json=payload) as resp:
                if resp.status_code >= 400:
                    body = resp.read().decode("utf-8", errors="replace")
                    err = classify_http_failure(
                        provider=self.provider_name,
                        model=selected_model,
                        http_status=resp.status_code,
                        body_text=body,
                        headers=dict(resp.headers),
                    )
                    self._record_failure(
                        selected_model, err, latency_ms=(time.perf_counter() - t0) * 1000.0, role=role
                    )
                    raise err

                for line in resp.iter_lines():
                    if not line:
                        continue
                    text_line = line.strip()
                    if not text_line.startswith("data:"):
                        continue
                    chunk_raw = text_line[5:].strip()
                    if chunk_raw == "[DONE]":
                        break
                    try:
                        chunk_obj = json.loads(chunk_raw)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(chunk_obj.get("usage"), dict):
                        usage = chunk_obj["usage"]
                    choices = chunk_obj.get("choices") or []
                    if choices:
                        delta = (choices[0].get("delta") or {}).get("content")
                        if delta:
                            received = True
                            yield str(delta)

                if not received:
                    err = ClassifiedProviderError(
                        f"{self.provider_name} stream ended without output tokens.",
                        category="provider_unavailable",
                        provider=self.provider_name,
                        model=selected_model,
                        retryable=True,
                    )
                    self._record_failure(
                        selected_model, err, latency_ms=(time.perf_counter() - t0) * 1000.0, role=role
                    )
                    raise err

                self._record_success(
                    selected_model,
                    usage=usage,
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    headers=dict(resp.headers),
                    role=role,
                )
        except httpx.TimeoutException as exc:
            err = ClassifiedProviderError(
                f"{self.provider_name} stream timed out.",
                category="provider_timeout",
                provider=self.provider_name,
                model=selected_model,
                http_status=504,
                retryable=not received,
            )
            self._record_failure(selected_model, err, latency_ms=(time.perf_counter() - t0) * 1000.0, role=role)
            raise err from exc
        except httpx.RequestError as exc:
            err = ClassifiedProviderError(
                f"{self.provider_name} stream connection error: {type(exc).__name__}",
                category="connection_error",
                provider=self.provider_name,
                model=selected_model,
                retryable=not received,
            )
            self._record_failure(selected_model, err, latency_ms=(time.perf_counter() - t0) * 1000.0, role=role)
            raise err from exc
        finally:
            if own_client:
                client.close()
            if acquired and self.quota_manager is not None:
                self.quota_manager.release_slot(self.provider_name)

    def _record_success(
        self,
        model: str,
        *,
        usage: dict[str, Any],
        latency_ms: float,
        headers: dict[str, Any],
        role: str | None,
    ) -> None:
        record_chat_completion(usage, model, step=role or "chat", provider=self.provider_name)
        u = dict(usage or {})
        in_tok = int(u.get("input_tokens") or u.get("prompt_tokens") or 0)
        out_tok = int(u.get("output_tokens") or u.get("completion_tokens") or 0)
        tot_tok = int(u.get("total_tokens") or (in_tok + out_tok))
        self.last_call_metrics = {
            "provider": self.provider_name,
            "model": model,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "total_tokens": tot_tok,
            "latency_ms": round(float(latency_ms), 2),
        }
        if self.health_tracker is not None:
            self.health_tracker.record_success(self.provider_name, latency_ms, model=model)
        if self.quota_manager is not None:
            tokens = int((usage or {}).get("total_tokens") or 0)
            self.quota_manager.record_request(
                self.provider_name, model, tokens=tokens, response_headers=headers
            )
        if self.usage_tracker is not None:
            self.usage_tracker.record(
                provider=self.provider_name,
                model=model,
                usage=usage,
                latency_ms=latency_ms,
                role=role,
            )

    def _record_failure(
        self,
        model: str,
        err: ClassifiedProviderError,
        *,
        latency_ms: float,
        role: str | None,
    ) -> None:
        if self.health_tracker is not None:
            self.health_tracker.record_failure(
                self.provider_name,
                err.category,
                model=model,
                limit_scope=err.limit_scope,
                cooldown_seconds=err.retry_after_seconds,
                reset_at_epoch=err.reset_at_epoch,
                reset_is_authoritative=err.reset_is_authoritative,
            )
        if self.quota_manager is not None and err.category in {"quota_exhausted", "rate_limited", "billing_blocked"}:
            self.quota_manager.mark_exhausted(
                self.provider_name,
                model,
                cooldown_seconds=err.retry_after_seconds,
                reset_at_epoch=err.reset_at_epoch,
                reason=err.category,
                limit_scope=err.limit_scope,
                reset_is_authoritative=err.reset_is_authoritative,
            )
        if self.usage_tracker is not None:
            self.usage_tracker.record(
                provider=self.provider_name,
                model=model,
                latency_ms=latency_ms,
                error_category=err.category,
                role=role,
            )
