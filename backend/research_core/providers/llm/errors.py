"""Standardized error taxonomy, secret redaction, and HTTP/SDK classification for LLM providers."""

from __future__ import annotations

import re
from typing import Any, Literal

from research_core.exceptions import ProviderGenerationError

ProviderErrorCategory = Literal[
    "authentication_failed",
    "invalid_request",
    "invalid_model",
    "unsupported_feature",
    "rate_limited",
    "quota_exhausted",
    "context_length_exceeded",
    "provider_unavailable",
    "provider_timeout",
    "connection_error",
    "malformed_structured_output",
    "unknown_provider_error",
]

_SECRET_RE = re.compile(
    r"(?i)(bearer\s+[a-z0-9._\-]{10,}|(gsk_|AIza|sk-or-|sk-|tvly-|BSA|exa-)[a-zA-Z0-9._\-]{6,})"
)


def redact_secrets(text: Any) -> str:
    return _SECRET_RE.sub("[REDACTED_CREDENTIAL]", str(text or ""))


class ClassifiedProviderError(ProviderGenerationError):
    """Provider error annotated with canonical category, status code, retryability, and retry_after."""

    def __init__(
        self,
        message: str,
        *,
        category: ProviderErrorCategory,
        provider: str,
        model: str = "",
        http_status: int | None = None,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
        diagnostics: dict[str, Any] | None = None,
    ) -> None:
        clean_msg = redact_secrets(message)
        diag = {
            "provider": provider,
            "model": model,
            "category": category,
            "provider_error_classification": category,
            "http_status": http_status,
            "retryable": retryable,
            "retry_after_seconds": retry_after_seconds,
            **(diagnostics or {}),
        }
        super().__init__(clean_msg, diagnostics=diag)
        self.category: ProviderErrorCategory = category
        self.provider = provider
        self.model = model
        self.http_status = http_status
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds


def parse_retry_after(headers: dict[str, Any] | None, body_text: str = "") -> float | None:
    if headers:
        lower = {str(k).lower(): str(v) for k, v in headers.items()}
        raw = lower.get("retry-after") or lower.get("x-ratelimit-reset-requests")
        if raw:
            m = re.search(r"(\d+(?:\.\d+)?)", raw)
            if m:
                return min(max(float(m.group(1)), 0.5), 300.0)
    m = (
        re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", body_text or "")
        or re.search(r"try again in\s+(\d+(?:\.\d+)?)\s*s", body_text or "", re.IGNORECASE)
        or re.search(r"retry[- ]after[: ]+(\d+(?:\.\d+)?)", body_text or "", re.IGNORECASE)
    )
    if m:
        return min(max(float(m.group(1)), 0.5), 300.0)
    return None


def classify_http_failure(
    *,
    provider: str,
    model: str,
    http_status: int | None,
    body_text: str,
    headers: dict[str, Any] | None = None,
) -> ClassifiedProviderError:
    safe_body = redact_secrets(body_text)[:600]
    low = safe_body.lower()
    retry_after = parse_retry_after(headers, safe_body)

    if http_status in (401, 403) or "invalid api key" in low or "unauthorized" in low:
        return ClassifiedProviderError(
            f"{provider} authentication failed ({http_status or 401}).",
            category="authentication_failed",
            provider=provider,
            model=model,
            http_status=http_status or 401,
            retryable=False,
        )

    if http_status == 402 or any(
        tok in low
        for tok in (
            "daily",
            "per day",
            "requests per day",
            "tokens per day",
            "rpd",
            "tpd",
            "quota exceeded",
            "insufficient_quota",
            "payment_method_required",
            "payment method is required",
            "credit",
            "free tier limit",
        )
    ):
        return ClassifiedProviderError(
            f"{provider} free-tier/daily quota or billing limit exhausted ({model}).",
            category="quota_exhausted",
            provider=provider,
            model=model,
            http_status=http_status or 429,
            retryable=False,
            retry_after_seconds=retry_after,
        )

    if http_status == 413 or any(
        tok in low for tok in ("tokens per minute", "itpm", "request too large", "payload too large")
    ):
        return ClassifiedProviderError(
            f"{provider} request size / TPM limit exceeded for {model}.",
            category="rate_limited",
            provider=provider,
            model=model,
            http_status=http_status or 413,
            retryable=False,
            retry_after_seconds=retry_after,
        )

    if http_status == 429 or "rate limit" in low or "too many requests" in low:
        return ClassifiedProviderError(
            f"{provider} rate limit reached for {model}.",
            category="rate_limited",
            provider=provider,
            model=model,
            http_status=429,
            retryable=True,
            retry_after_seconds=retry_after,
        )

    if any(tok in low for tok in ("context length", "maximum context", "too many tokens", "token limit")):
        return ClassifiedProviderError(
            f"{provider} context length exceeded for {model}.",
            category="context_length_exceeded",
            provider=provider,
            model=model,
            http_status=http_status or 400,
            retryable=False,
        )

    if http_status == 404 or any(
        tok in low for tok in ("model_not_found", "model not found", "does not exist", "unknown model", "unsupported model")
    ):
        return ClassifiedProviderError(
            f"{provider} rejected model '{model}' as invalid or unavailable.",
            category="invalid_model",
            provider=provider,
            model=model,
            http_status=http_status or 404,
            retryable=False,
        )

    if any(
        tok in low
        for tok in (
            "json_validate_failed",
            "failed to generate json",
            "parsing failed",
            "could not be parsed",
            "failed_generation",
        )
    ):
        return ClassifiedProviderError(
            f"{provider} structured JSON generation failed ({model}): {safe_body[:180]}",
            category="malformed_structured_output",
            provider=provider,
            model=model,
            http_status=http_status or 400,
            retryable=True,
        )

    if any(
        tok in low
        for tok in ("response_format", "json_schema", "tool_choice", "parallel_tool_calls", "not supported")
    ):
        return ClassifiedProviderError(
            f"{provider} model '{model}' does not support requested feature: {safe_body[:160]}",
            category="unsupported_feature",
            provider=provider,
            model=model,
            http_status=http_status or 400,
            retryable=False,
        )

    if http_status is not None and 400 <= http_status < 500:
        return ClassifiedProviderError(
            f"{provider} invalid request ({http_status}): {safe_body[:180]}",
            category="invalid_request",
            provider=provider,
            model=model,
            http_status=http_status,
            retryable=False,
        )

    if http_status in (502, 503, 504, 500) or (http_status is not None and http_status >= 500):
        return ClassifiedProviderError(
            f"{provider} temporarily unavailable ({http_status}).",
            category="provider_unavailable",
            provider=provider,
            model=model,
            http_status=http_status,
            retryable=True,
            retry_after_seconds=retry_after,
        )

    return ClassifiedProviderError(
        f"{provider} error ({http_status}): {safe_body[:180]}",
        category="unknown_provider_error",
        provider=provider,
        model=model,
        http_status=http_status,
        retryable=False,
    )
