"""Provider health tracking, redacted usage tracking, and retry policy for the LLM gateway."""

from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from research_core.providers.llm.errors import ClassifiedProviderError

_HEALTH_LOCK = threading.Lock()
_USAGE_LOCK = threading.Lock()


@dataclass
class ProviderHealthRecord:
    provider: str
    state: str = "closed"  # closed | open | half_open
    consecutive_failures: int = 0
    total_successes: int = 0
    total_failures: int = 0
    last_error_category: str | None = None
    last_latency_ms: float | None = None
    avg_latency_ms: float | None = None
    opened_until: float = 0.0
    cooldown_reason: str = ""


class ProviderHealthTracker:
    """Tracks per-provider (and per-provider+model) runtime health cleanly."""

    def __init__(self, *, failure_threshold: int = 3, default_cooldown_seconds: float = 300.0) -> None:
        self._threshold = max(1, int(failure_threshold))
        self._cooldown = max(5.0, float(default_cooldown_seconds))
        self._records: dict[str, ProviderHealthRecord] = {}

    def _entry(self, key: str) -> ProviderHealthRecord:
        rec = self._records.get(key)
        if rec is None:
            rec = ProviderHealthRecord(provider=key)
            self._records[key] = rec
        return rec

    def is_available(self, provider: str, model: str | None = None) -> bool:
        now = time.monotonic()
        keys = [provider.lower()]
        if model:
            keys.append(f"{provider.lower()}:{model}")
        with _HEALTH_LOCK:
            for key in keys:
                rec = self._records.get(key)
                if rec is None:
                    continue
                if rec.state == "open":
                    if now >= rec.opened_until:
                        rec.state = "half_open"
                    else:
                        return False
            return True

    def record_success(self, provider: str, latency_ms: float, model: str | None = None) -> None:
        keys = [provider.lower()]
        if model:
            keys.append(f"{provider.lower()}:{model}")
        with _HEALTH_LOCK:
            for key in keys:
                rec = self._entry(key)
                rec.state = "closed"
                rec.consecutive_failures = 0
                rec.total_successes += 1
                rec.opened_until = 0.0
                rec.cooldown_reason = ""
                rec.last_latency_ms = round(latency_ms, 2)
                if rec.avg_latency_ms is None:
                    rec.avg_latency_ms = round(latency_ms, 2)
                else:
                    rec.avg_latency_ms = round(0.7 * rec.avg_latency_ms + 0.3 * latency_ms, 2)

    def record_failure(
        self,
        provider: str,
        category: str,
        *,
        model: str | None = None,
        cooldown_seconds: float | None = None,
    ) -> None:
        keys = [f"{provider.lower()}:{model}"] if model else [provider.lower()]
        if category in {"authentication_failed", "quota_exhausted"} and model:
            # Authentication issues disable the provider; quota exhaustion cools down the model (and provider if quota is shared).
            if category == "authentication_failed":
                keys = [provider.lower(), f"{provider.lower()}:{model}"]
        now = time.monotonic()
        with _HEALTH_LOCK:
            for key in keys:
                rec = self._entry(key)
                rec.total_failures += 1
                rec.consecutive_failures += 1
                rec.last_error_category = category
                if category == "quota_exhausted":
                    cd = cooldown_seconds if cooldown_seconds is not None else self._cooldown
                    rec.state = "open"
                    rec.opened_until = now + max(5.0, float(cd))
                    rec.cooldown_reason = "quota_exhausted"
                elif category == "authentication_failed":
                    rec.state = "open"
                    rec.opened_until = now + max(60.0, float(cooldown_seconds or self._cooldown))
                    rec.cooldown_reason = "authentication_failed"
                elif rec.consecutive_failures >= self._threshold:
                    rec.state = "open"
                    rec.opened_until = now + max(10.0, float(cooldown_seconds or 30.0))
                    rec.cooldown_reason = category

    def avg_latency_ms(self, provider: str, model: str | None = None) -> float:
        key = f"{provider.lower()}:{model}" if model else provider.lower()
        with _HEALTH_LOCK:
            rec = self._records.get(key) or self._records.get(provider.lower())
            return float(rec.avg_latency_ms) if rec and rec.avg_latency_ms is not None else 0.0

    def snapshot(self) -> dict[str, dict[str, Any]]:
        now = time.monotonic()
        with _HEALTH_LOCK:
            out: dict[str, dict[str, Any]] = {}
            for key, rec in self._records.items():
                remaining = round(max(0.0, rec.opened_until - now), 1) if rec.state == "open" else 0.0
                out[key] = {
                    "key": key,
                    "state": rec.state,
                    "consecutive_failures": rec.consecutive_failures,
                    "total_successes": rec.total_successes,
                    "total_failures": rec.total_failures,
                    "last_error_category": rec.last_error_category,
                    "last_latency_ms": rec.last_latency_ms,
                    "avg_latency_ms": rec.avg_latency_ms,
                    "cooldown_remaining_seconds": remaining,
                    "cooldown_reason": rec.cooldown_reason,
                }
            return out

    def reset(self) -> None:
        with _HEALTH_LOCK:
            self._records.clear()


@dataclass
class UsageRecord:
    provider: str
    model: str
    requests: int = 0
    errors: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    last_latency_ms: float | None = None
    last_used_at: float | None = None


class ProviderUsageTracker:
    """In-process redacted usage accounting per provider+model."""

    def __init__(self) -> None:
        self._usage: dict[tuple[str, str], UsageRecord] = {}
        self._recent_events: list[dict[str, Any]] = []

    def record(
        self,
        *,
        provider: str,
        model: str,
        usage: dict[str, Any] | None = None,
        latency_ms: float | None = None,
        error_category: str | None = None,
        role: str | None = None,
    ) -> None:
        key = (provider.lower(), model)
        u = usage or {}
        p_tok = int(u.get("prompt_tokens") or u.get("input_tokens") or 0)
        c_tok = int(u.get("completion_tokens") or u.get("output_tokens") or 0)
        t_tok = int(u.get("total_tokens") or (p_tok + c_tok))
        now = time.time()
        with _USAGE_LOCK:
            rec = self._usage.get(key)
            if rec is None:
                rec = UsageRecord(provider=key[0], model=key[1])
                self._usage[key] = rec
            rec.requests += 1
            if error_category:
                rec.errors += 1
            rec.prompt_tokens += max(0, p_tok)
            rec.completion_tokens += max(0, c_tok)
            rec.total_tokens += max(0, t_tok)
            rec.last_used_at = now
            if latency_ms is not None:
                rec.last_latency_ms = round(latency_ms, 2)
            self._recent_events.append(
                {
                    "provider": key[0],
                    "model": key[1],
                    "role": role,
                    "prompt_tokens": p_tok,
                    "completion_tokens": c_tok,
                    "total_tokens": t_tok,
                    "latency_ms": round(latency_ms, 2) if latency_ms is not None else None,
                    "error_category": error_category,
                    "timestamp": now,
                }
            )
            if len(self._recent_events) > 200:
                self._recent_events = self._recent_events[-200:]

    def snapshot(self) -> dict[str, Any]:
        with _USAGE_LOCK:
            by_model = [
                {
                    "provider": rec.provider,
                    "model": rec.model,
                    "requests": rec.requests,
                    "errors": rec.errors,
                    "prompt_tokens": rec.prompt_tokens,
                    "completion_tokens": rec.completion_tokens,
                    "total_tokens": rec.total_tokens,
                    "last_latency_ms": rec.last_latency_ms,
                }
                for rec in self._usage.values()
            ]
            return {
                "by_model": by_model,
                "recent_events_count": len(self._recent_events),
                "recent_events": list(self._recent_events[-25:]),
            }


def execute_with_retry(
    fn: Callable[[], Any],
    *,
    max_retries: int = 2,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Any:
    """Bounded retry with Retry-After support; never retries auth, quota_exhausted, or invalid request errors."""
    last_exc: Exception | None = None
    for attempt in range(max(0, max_retries) + 1):
        try:
            return fn()
        except ClassifiedProviderError as exc:
            last_exc = exc
            if not exc.retryable or exc.category in {
                "authentication_failed",
                "invalid_request",
                "invalid_model",
                "unsupported_feature",
                "quota_exhausted",
                "context_length_exceeded",
            }:
                raise
            if attempt >= max_retries:
                raise
            delay = exc.retry_after_seconds
            if delay is None:
                delay = min(16.0, (2 ** attempt) + random.uniform(0.1, 0.7))
            sleep_fn(min(delay, 30.0))
    assert last_exc is not None
    raise last_exc
