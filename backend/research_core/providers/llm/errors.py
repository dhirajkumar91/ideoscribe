"""Standardized error taxonomy, secret redaction, reset-time parsing, and HTTP/SDK classification."""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Literal

from research_core.exceptions import ProviderGenerationError

ProviderErrorCategory = Literal[
    "authentication_failed",
    "billing_blocked",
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

LimitScope = Literal[
    "none",
    "rpm",
    "tpm",
    "payload",
    "short_term",
    "daily",
    "monthly",
    "quota",
    "billing",
    "auth",
    "transient",
]

_SECRET_RE = re.compile(
    r"(?i)(bearer\s+[a-z0-9._\-]{10,}|(gsk_|AIza|AQ\.Ab|sk-or-|sk-|tvly-|BSA|exa[_-]|jina_)[a-zA-Z0-9._\-]{6,})"
)


def redact_secrets(text: Any) -> str:
    return _SECRET_RE.sub("[REDACTED_CREDENTIAL]", str(text or ""))


def _seconds_until_next_utc_midnight() -> float:
    now = datetime.now(timezone.utc)
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    return max(3600.0, (tomorrow - now).total_seconds())


def _parse_duration_token(raw: str) -> float | None:
    """Parse durations like '45', '12.5s', '1m30s', '14h30m5.6s', '2h'."""
    text = (raw or "").strip()
    if not text:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    if re.fullmatch(r"\d+(?:\.\d+)?ms", text, re.IGNORECASE):
        return float(text[:-2]) / 1000.0
    m = re.fullmatch(
        r"(?:(\d+(?:\.\d+)?)d)?(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m)?(?:(\d+(?:\.\d+)?)s)?",
        text.lower(),
    )
    if m and any(m.groups()):
        days, hours, mins, secs = (float(g) if g else 0.0 for g in m.groups())
        total = days * 86400.0 + hours * 3600.0 + mins * 60.0 + secs
        return total if total > 0 else None
    return None


def parse_reset_info(
    headers: dict[str, Any] | None,
    body_text: str = "",
) -> tuple[float | None, bool]:
    """Extract (delay_seconds, is_authoritative) from provider headers or error body.

    Preserves full multi-hour delays (e.g. Gemini daily quota retryDelay=52205s).
    """
    if headers:
        lower = {str(k).lower(): str(v).strip() for k, v in headers.items()}
        for h_name in ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens", "x-ratelimit-reset"):
            raw = lower.get(h_name)
            if not raw:
                continue
            dur = _parse_duration_token(raw)
            if dur is not None and dur > 0:
                return max(0.5, dur), True
            # Handle HTTP-date Retry-After header.
            if h_name == "retry-after":
                try:
                    dt = parsedate_to_datetime(raw)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    delta = (dt - datetime.now(timezone.utc)).total_seconds()
                    if delta > 0:
                        return max(0.5, delta), True
                except (TypeError, ValueError):
                    pass

    text = body_text or ""
    for pattern in (
        r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)\s*s",
        r"please retry in\s+([0-9dhms.]+)",
        r"try again in\s+([0-9dhms.]+)",
        r"retry[- ]after[: ]+([0-9dhms.]+)",
    ):
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            dur = _parse_duration_token(m.group(1))
            if dur is not None and dur > 0:
                return max(0.5, dur), True
    return None, False


def parse_retry_after(headers: dict[str, Any] | None, body_text: str = "") -> float | None:
    delay, _auth = parse_reset_info(headers, body_text)
    return delay


class ClassifiedProviderError(ProviderGenerationError):
    """Provider error annotated with canonical category, limit scope, reset timestamp, and retryability."""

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
        limit_scope: LimitScope = "none",
        reset_at_epoch: float | None = None,
        reset_is_authoritative: bool = False,
        diagnostics: dict[str, Any] | None = None,
    ) -> None:
        clean_msg = redact_secrets(message)
        computed_reset = reset_at_epoch
        if computed_reset is None and retry_after_seconds is not None and retry_after_seconds > 0:
            computed_reset = time.time() + float(retry_after_seconds)
        diag = {
            "provider": provider,
            "model": model,
            "category": category,
            "provider_error_classification": category,
            "limit_scope": limit_scope,
            "http_status": http_status,
            "retryable": retryable,
            "retry_after_seconds": retry_after_seconds,
            "reset_at_epoch": computed_reset,
            "reset_is_authoritative": reset_is_authoritative,
            **(diagnostics or {}),
        }
        super().__init__(clean_msg, diagnostics=diag)
        self.category: ProviderErrorCategory = category
        self.provider = provider
        self.model = model
        self.http_status = http_status
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds
        self.limit_scope: LimitScope = limit_scope
        self.reset_at_epoch: float | None = computed_reset
        self.reset_is_authoritative: bool = reset_is_authoritative


def classify_http_failure(
    *,
    provider: str,
    model: str,
    http_status: int | None,
    body_text: str,
    headers: dict[str, Any] | None = None,
) -> ClassifiedProviderError:
    safe_body = redact_secrets(body_text)[:1200]
    low = safe_body.lower()
    raw_delay, is_auth = parse_reset_info(headers, safe_body)

    # 1. Authentication & authorization errors (401, 403)
    if http_status in (401, 403) or any(
        tok in low
        for tok in (
            "invalid api key",
            "api key not valid",
            "api_key_invalid",
            "unauthorized",
            "invalid_api_key",
            "permission denied",
        )
    ):
        return ClassifiedProviderError(
            f"{provider} authentication failed ({http_status or 401}).",
            category="authentication_failed",
            provider=provider,
            model=model,
            http_status=http_status or 401,
            retryable=False,
            limit_scope="auth",
        )

    # 2. Billing / insufficient balance / payment required (402 and explicit billing messages)
    if http_status == 402 or any(
        tok in low
        for tok in (
            "payment required",
            "payment_required",
            "payment_method_required",
            "payment method is required",
            "insufficient balance",
            "insufficient credits",
            "insufficient_credits",
            "credit balance is too low",
            "billing disabled",
            "billing not enabled",
            "account deactivated",
            "no credits remaining",
            "out of credits",
        )
    ):
        delay = raw_delay if raw_delay is not None else 3600.0
        return ClassifiedProviderError(
            f"{provider} billing or credit balance is exhausted ({http_status or 402}).",
            category="billing_blocked",
            provider=provider,
            model=model,
            http_status=http_status or 402,
            retryable=False,
            retry_after_seconds=delay,
            limit_scope="billing",
            reset_is_authoritative=is_auth,
        )

    # 3. Monthly quota exhaustion
    if any(tok in low for tok in ("per month", "monthly quota", "monthly limit", "monthly token", "permonth")):
        delay = raw_delay if raw_delay is not None else 86400.0
        return ClassifiedProviderError(
            f"{provider} monthly quota exhausted ({model}).",
            category="quota_exhausted",
            provider=provider,
            model=model,
            http_status=http_status or 429,
            retryable=False,
            retry_after_seconds=delay,
            limit_scope="monthly",
            reset_is_authoritative=is_auth,
        )

    # 4. Daily quota exhaustion (RPD / TPD / PerDayPerProject)
    if any(
        tok in low
        for tok in (
            "daily",
            "per day",
            "requests per day",
            "tokens per day",
            "perdayperproject",
            "generate_content_free_tier_requests_per_day",
            "rpd",
            "tpd",
        )
    ):
        delay = raw_delay if raw_delay is not None else _seconds_until_next_utc_midnight()
        return ClassifiedProviderError(
            f"{provider} daily quota exhausted ({model}).",
            category="quota_exhausted",
            provider=provider,
            model=model,
            http_status=http_status or 429,
            retryable=False,
            retry_after_seconds=delay,
            limit_scope="daily",
            reset_is_authoritative=is_auth,
        )

    # 5. Generic quota exhaustion
    if any(tok in low for tok in ("quota exceeded", "insufficient_quota", "free tier limit", "credit")):
        delay = raw_delay if raw_delay is not None else 3600.0
        return ClassifiedProviderError(
            f"{provider} quota limit exhausted ({model}).",
            category="quota_exhausted",
            provider=provider,
            model=model,
            http_status=http_status or 429,
            retryable=False,
            retry_after_seconds=delay,
            limit_scope="quota",
            reset_is_authoritative=is_auth,
        )

    # 6. Payload / TPM limits (413 or explicit TPM wording)
    if http_status == 413 or any(
        tok in low for tok in ("tokens per minute", "itpm", "otpm", "tpm", "request too large", "payload too large")
    ):
        scope: LimitScope = "payload" if http_status == 413 and "token" not in low else "tpm"
        return ClassifiedProviderError(
            f"{provider} {scope.upper()} rate limit exceeded for {model}.",
            category="rate_limited",
            provider=provider,
            model=model,
            http_status=http_status or 413,
            retryable=True,
            retry_after_seconds=raw_delay,
            limit_scope=scope,
            reset_is_authoritative=is_auth,
        )

    # 7. Short-term rate limits (429 / RPM / throttling)
    if http_status == 429 or "rate limit" in low or "too many requests" in low or "requests per minute" in low:
        scope = "rpm" if any(t in low for t in ("requests per minute", "rpm")) else "short_term"
        return ClassifiedProviderError(
            f"{provider} rate limit ({scope}) reached for {model}.",
            category="rate_limited",
            provider=provider,
            model=model,
            http_status=429,
            retryable=True,
            retry_after_seconds=raw_delay,
            limit_scope=scope,
            reset_is_authoritative=is_auth,
        )

    # 8. Context window exceeded
    if any(tok in low for tok in ("context length", "maximum context", "too many tokens", "token limit")):
        return ClassifiedProviderError(
            f"{provider} context length exceeded for {model}.",
            category="context_length_exceeded",
            provider=provider,
            model=model,
            http_status=http_status or 400,
            retryable=False,
        )

    # 9. Invalid / unsupported model
    if http_status == 404 or any(
        tok in low
        for tok in ("model_not_found", "model not found", "does not exist", "unknown model", "unsupported model")
    ):
        return ClassifiedProviderError(
            f"{provider} rejected model '{model}' as invalid or unavailable.",
            category="invalid_model",
            provider=provider,
            model=model,
            http_status=http_status or 404,
            retryable=False,
        )

    # 10. Structured JSON validation error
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

    # 11. Unsupported feature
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

    # 12. Request timeout (408)
    if http_status == 408:
        return ClassifiedProviderError(
            f"{provider} request timed out (408).",
            category="provider_timeout",
            provider=provider,
            model=model,
            http_status=408,
            retryable=True,
            limit_scope="transient",
        )

    # 13. Other 4xx
    if http_status is not None and 400 <= http_status < 500:
        return ClassifiedProviderError(
            f"{provider} invalid request ({http_status}): {safe_body[:180]}",
            category="invalid_request",
            provider=provider,
            model=model,
            http_status=http_status,
            retryable=False,
        )

    # 14. Transient 5xx
    if http_status is not None and http_status >= 500:
        return ClassifiedProviderError(
            f"{provider} temporarily unavailable ({http_status}).",
            category="provider_unavailable",
            provider=provider,
            model=model,
            http_status=http_status,
            retryable=True,
            retry_after_seconds=raw_delay,
            limit_scope="transient",
            reset_is_authoritative=is_auth,
        )

    return ClassifiedProviderError(
        f"{provider} error ({http_status}): {safe_body[:180]}",
        category="unknown_provider_error",
        provider=provider,
        model=model,
        http_status=http_status,
        retryable=False,
    )
