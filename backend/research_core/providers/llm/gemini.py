
"""Google Gemini implementation of the host-neutral LLM interface."""

from __future__ import annotations

import copy
import logging
import os
import re
import threading
import time
from typing import Any
from uuid import uuid4

from research_core.exceptions import (
    ProviderConfigurationError,
    ProviderGenerationError,
)
from .base import LLMProvider, LLMResponse

logger = logging.getLogger(__name__)

_PACE_LOCK = threading.Lock()
_LAST_REQUEST = 0.0

_RETRYABLE_CODES = {408, 429, 500, 502, 503, 504}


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
        client: Any | None = None,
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

        self._sleep = sleep

        if client is None:
            try:
                from google import genai
            except ImportError as exc:
                raise ProviderConfigurationError(
                    "Install google-genai to use GeminiProvider: "
                    "python -m pip install -r requirements.txt"
                ) from exc

            if self.api_mode == "developer":
                if not self.api_key:
                    raise ProviderConfigurationError(
                        "GEMINI_API_KEY is required when "
                        "GEMINI_API_MODE=developer"
                    )

                client = genai.Client(api_key=self.api_key)

            else:
                if not self.project:
                    raise ProviderConfigurationError(
                        "GOOGLE_CLOUD_PROJECT is required when "
                        "GEMINI_API_MODE=agent_platform"
                    )

                try:
                    client = genai.Client(
                        enterprise=True,
                        project=self.project,
                        location=self.location,
                    )
                except TypeError as exc:
                    raise ProviderConfigurationError(
                        "The installed google-genai SDK does not support "
                        "enterprise mode. Upgrade it with: "
                        "python -m pip install --upgrade "
                        "'google-genai>=2.34.0'"
                    ) from exc

        self.client = client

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
    def _failure_classification(
        error: Exception,
        status: int | None,
    ) -> str:
        if status in (401, 403):
            return "authentication_or_permission"

        if status == 404:
            return "model_or_endpoint_not_found"

        if status == 429:
            return "quota_or_rate_limit"

        if status in _RETRYABLE_CODES:
            return "transient_provider_failure"

        if status is not None and 400 <= status < 500:
            return "invalid_request_or_schema"

        if isinstance(error, (TimeoutError, ConnectionError, OSError)):
            return "network_failure"

        if isinstance(error, ValueError):
            return "invalid_request_or_schema"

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
        global _LAST_REQUEST

        with _PACE_LOCK:
            wait = self.request_interval - (
                time.monotonic() - _LAST_REQUEST
            )

            if wait > 0:
                self._sleep(wait)

            _LAST_REQUEST = time.monotonic()

    def _generate_one(
        self,
        contents: Any,
        model: str,
        temperature: float,
        response_mime_type: str | None,
        response_schema: Any | None,
    ) -> Any:
        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            try:
                self._pace()

                config: dict[str, Any] = {
                    "temperature": temperature,
                }

                if response_mime_type:
                    config["response_mime_type"] = response_mime_type

                if response_schema is not None:
                    config["response_json_schema"] = _to_gemini_schema(
                        response_schema,
                        allow_additional_properties=self.api_mode == "agent_platform",
                    )

                return self.client.models.generate_content(
                    model=model,
                    contents=contents,
                    config=config,
                )

            except Exception as exc:
                last_error = exc

                is_retryable = (
                    self._status(exc) in _RETRYABLE_CODES
                    or isinstance(
                        exc,
                        (TimeoutError, ConnectionError, OSError),
                    )
                )

                if (
                    self._daily_quota(exc)
                    or not is_retryable
                    or attempt == self.max_retries
                ):
                    break

                delay = self._retry_after(exc) or min(
                    2 ** attempt,
                    30,
                )

                logger.warning(
                    "Gemini transient failure for model %s "
                    "(attempt %d/%d); retrying",
                    model,
                    attempt,
                    self.max_retries,
                )

                self._sleep(delay)

        assert last_error is not None
        raise last_error

    def generate(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
    ) -> LLMResponse:
        models = [model or self.model]

        if self.fallback_model and self.fallback_model not in models:
            models.append(self.fallback_model)

        correlation_id = str(uuid4())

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
                response = self._generate_one(
                    prompt,
                    selected,
                    temperature,
                    response_mime_type,
                    response_schema,
                )

                response_text = getattr(response, "text", None)

                if not response_text:
                    raise ValueError("Gemini returned an empty response")

                return LLMResponse(
                    text=response_text,
                    model=selected,
                    provider="gemini",
                    usage=_usage_dict(response),
                    raw_response=response,
                )

            except Exception as exc:
                last_error = exc
                status = self._status(exc)

                classification = self._failure_classification(
                    exc,
                    status,
                )

                last_diagnostics = {
                    "correlation_id": correlation_id,
                    "selected_model": selected,
                    "fallback_model": self.fallback_model or None,
                    "failure_category": type(exc).__name__,
                    "failure_message": str(exc)[:1500],
                    "http_status": status,
                    "provider_error_classification": classification,
                    "structured_output": response_schema is not None,
                    "response_mime_type": response_mime_type,
                }

                logger.exception(
                    "Gemini generation failed "
                    "correlation_id=%s model=%s "
                    "exception_type=%s classification=%s",
                    correlation_id,
                    selected,
                    type(exc).__name__,
                    classification,
                )

        raise ProviderGenerationError(
            "Gemini generation failed for configured models "
            f"({type(last_error).__name__})",
            diagnostics=last_diagnostics,
        ) from last_error

    def _stream_one(
        self,
        contents: Any,
        model: str,
        temperature: float,
    ):
        """
        Stream native Gemini response chunks.

        Retries are allowed only before the first text chunk.
        Retrying after partial output could duplicate generated text.
        """
        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            received_text = False

            try:
                self._pace()

                config = {
                    "temperature": temperature,
                }

                stream = self.client.models.generate_content_stream(
                    model=model,
                    contents=contents,
                    config=config,
                )

                for chunk in stream:
                    chunk_text = getattr(chunk, "text", None)

                    if not chunk_text:
                        continue

                    received_text = True
                    yield chunk_text

                return

            except Exception as exc:
                last_error = exc

                if received_text:
                    raise ProviderGenerationError(
                        "Gemini streaming failed after partial output "
                        f"({type(exc).__name__})"
                    ) from exc

                is_retryable = (
                    self._status(exc) in _RETRYABLE_CODES
                    or isinstance(
                        exc,
                        (TimeoutError, ConnectionError, OSError),
                    )
                )

                if (
                    self._daily_quota(exc)
                    or not is_retryable
                    or attempt == self.max_retries
                ):
                    break

                delay = self._retry_after(exc) or min(
                    2 ** attempt,
                    30,
                )

                logger.warning(
                    "Gemini stream transient failure for model %s "
                    "(attempt %d/%d); retrying",
                    model,
                    attempt,
                    self.max_retries,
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
    ):
        """
        Generate native Gemini text chunks.

        The fallback model is used only if the primary model fails
        before returning any text.
        """
        models = [model or self.model]

        if self.fallback_model and self.fallback_model not in models:
            models.append(self.fallback_model)

        correlation_id = str(uuid4())
        last_error: Exception | None = None
        last_diagnostics: dict[str, Any] = {}

        for selected_model in models:
            received_text = False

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
                ):
                    received_text = True
                    yield chunk_text

                if not received_text:
                    raise ValueError("Gemini returned an empty stream")

                return

            except Exception as exc:
                last_error = exc

                status = self._status(exc)
                classification = self._failure_classification(
                    exc,
                    status,
                )

                last_diagnostics = {
                    "correlation_id": correlation_id,
                    "selected_model": selected_model,
                    "fallback_model": self.fallback_model or None,
                    "failure_category": type(exc).__name__,
                    "failure_message": str(exc)[:1500],
                    "http_status": status,
                    "provider_error_classification": classification,
                    "streaming": True,
                }

                logger.exception(
                    "Gemini streaming failed "
                    "correlation_id=%s model=%s",
                    correlation_id,
                    selected_model,
                )

                # Do not switch models after sending partial output.
                if received_text:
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
