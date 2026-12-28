"""Distributed Redis-backed provider health, cooldown, billing/auth block, and usage tracking."""

from __future__ import annotations

import json
import logging
import random
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from research_core.providers.llm.errors import ClassifiedProviderError
from research_core.redis_client import (
    get_redis_manager,
    model_cooldown_key,
    model_health_key,
    provider_auth_key,
    provider_billing_key,
    provider_health_key,
    router_metrics_key,
    usage_counter_key,
)

logger = logging.getLogger(__name__)

_HEALTH_LOCK = threading.Lock()
_USAGE_LOCK = threading.Lock()

# Conservative recovery defaults when provider does not supply an authoritative reset time.
DEFAULT_BILLING_COOLDOWN_S = 3600.0
DEFAULT_AUTH_COOLDOWN_S = 3600.0
DEFAULT_DAILY_QUOTA_COOLDOWN_S = 3600.0 * 6
DEFAULT_MONTHLY_QUOTA_COOLDOWN_S = 86400.0
DEFAULT_RATE_LIMIT_BASE_S = 5.0
DEFAULT_TRANSIENT_BASE_S = 5.0
MAX_SHORT_COOLDOWN_S = 180.0


@dataclass
class ProviderHealthRecord:
    provider: str
    state: str = "unknown"  # unknown | healthy | rate_limited | quota_exhausted | billing_blocked | authentication_failed | temporarily_unavailable
    consecutive_failures: int = 0
    total_successes: int = 0
    total_failures: int = 0
    last_error_category: str | None = None
    last_limit_scope: str = "none"
    last_latency_ms: float | None = None
    avg_latency_ms: float | None = None
    last_success_at: float | None = None
    last_failure_at: float | None = None
    cooldown_until_epoch: float = 0.0
    cooldown_reason: str = ""
    reset_is_authoritative: bool = False
    billing_blocked: bool = False
    auth_blocked: bool = False


class ProviderHealthTracker:
    """Tracks per-provider and per-provider+model health across workers via Redis with local fallback."""

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        default_cooldown_seconds: float = 300.0,
        redis_manager: Any | None = None,
    ) -> None:
        self._threshold = max(1, int(failure_threshold))
        self._default_cooldown = max(5.0, float(default_cooldown_seconds))
        self._redis_manager = redis_manager
        self._records: dict[str, ProviderHealthRecord] = {}

    def _redis(self) -> Any | None:
        mgr = self._redis_manager or get_redis_manager()
        try:
            return mgr.get_client()
        except Exception:
            return None

    def _mark_redis_err(self, exc: Exception) -> None:
        mgr = self._redis_manager or get_redis_manager()
        try:
            mgr.mark_operation_failure(exc)
        except Exception:
            pass

    def _entry(self, key: str) -> ProviderHealthRecord:
        rec = self._records.get(key)
        if rec is None:
            rec = ProviderHealthRecord(provider=key)
            self._records[key] = rec
        return rec

    def _compute_cooldown(
        self,
        category: str,
        *,
        limit_scope: str = "none",
        consecutive_failures: int = 1,
        cooldown_seconds: float | None = None,
        reset_at_epoch: float | None = None,
        reset_is_authoritative: bool = False,
    ) -> tuple[float, float, bool, str]:
        """Return (cooldown_seconds, reset_at_epoch, authoritative, status_label)."""
        now = time.time()
        if reset_at_epoch is not None and reset_at_epoch > now:
            cd = max(1.0, reset_at_epoch - now)
            auth = reset_is_authoritative
            target_reset = reset_at_epoch
        elif cooldown_seconds is not None and cooldown_seconds > 0:
            cd = float(cooldown_seconds)
            auth = reset_is_authoritative
            target_reset = now + cd
        else:
            auth = False
            if category == "billing_blocked":
                cd = DEFAULT_BILLING_COOLDOWN_S
            elif category == "authentication_failed":
                cd = DEFAULT_AUTH_COOLDOWN_S
            elif category == "quota_exhausted":
                if limit_scope == "monthly":
                    cd = DEFAULT_MONTHLY_QUOTA_COOLDOWN_S
                elif limit_scope == "daily":
                    cd = max(self._default_cooldown, DEFAULT_DAILY_QUOTA_COOLDOWN_S)
                else:
                    cd = max(self._default_cooldown, 900.0)
            elif category == "rate_limited":
                # Short exponential backoff with jitter for future requests; current request fails over immediately.
                exp = min(MAX_SHORT_COOLDOWN_S, DEFAULT_RATE_LIMIT_BASE_S * (2 ** max(0, consecutive_failures - 1)))
                cd = exp + random.uniform(0.2, 1.5)
            else:
                exp = min(MAX_SHORT_COOLDOWN_S, DEFAULT_TRANSIENT_BASE_S * (2 ** max(0, consecutive_failures - 1)))
                cd = exp + random.uniform(0.2, 1.5)
            target_reset = now + cd

        label_map = {
            "billing_blocked": "billing_blocked",
            "authentication_failed": "authentication_failed",
            "quota_exhausted": "quota_exhausted",
            "rate_limited": "rate_limited",
        }
        status = label_map.get(category, "temporarily_unavailable")
        return cd, target_reset, auth, status

    def _read_redis_json(self, r: Any, key: str) -> dict[str, Any] | None:
        try:
            raw = r.get(key)
            if not raw:
                return None
            val = json.loads(raw) if isinstance(raw, str) else raw
            return val if isinstance(val, dict) else None
        except Exception as exc:
            self._mark_redis_err(exc)
            return None

    def _write_redis_health(
        self,
        *,
        provider: str,
        model: str | None,
        provider_data: dict[str, Any] | None = None,
        model_data: dict[str, Any] | None = None,
        cooldown_data: dict[str, Any] | None = None,
        cooldown_ttl: int = 0,
        billing_data: dict[str, Any] | None = None,
        billing_ttl: int = 0,
        auth_data: dict[str, Any] | None = None,
        auth_ttl: int = 0,
        clear_billing: bool = False,
        clear_auth: bool = False,
        clear_cooldown: bool = False,
    ) -> None:
        r = self._redis()
        if r is None:
            return
        try:
            pipe = r.pipeline()
            if provider_data is not None:
                pipe.set(provider_health_key(provider), json.dumps(provider_data), ex=86400 * 7)
            if model and model_data is not None:
                pipe.set(model_health_key(provider, model), json.dumps(model_data), ex=86400 * 7)
            if model and cooldown_data is not None and cooldown_ttl > 0:
                pipe.set(model_cooldown_key(provider, model), json.dumps(cooldown_data), ex=max(1, int(cooldown_ttl)))
            if clear_cooldown and model:
                pipe.delete(model_cooldown_key(provider, model))
            if billing_data is not None and billing_ttl > 0:
                pipe.set(provider_billing_key(provider), json.dumps(billing_data), ex=max(60, int(billing_ttl)))
            if clear_billing:
                pipe.delete(provider_billing_key(provider))
            if auth_data is not None and auth_ttl > 0:
                pipe.set(provider_auth_key(provider), json.dumps(auth_data), ex=max(60, int(auth_ttl)))
            if clear_auth:
                pipe.delete(provider_auth_key(provider))
            pipe.execute()
        except Exception as exc:
            self._mark_redis_err(exc)

    def _serialize(self, rec: ProviderHealthRecord) -> dict[str, Any]:
        return {
            "provider": rec.provider,
            "state": rec.state,
            "consecutive_failures": rec.consecutive_failures,
            "total_successes": rec.total_successes,
            "total_failures": rec.total_failures,
            "last_error_category": rec.last_error_category,
            "last_limit_scope": rec.last_limit_scope,
            "last_latency_ms": rec.last_latency_ms,
            "avg_latency_ms": rec.avg_latency_ms,
            "last_success_at": rec.last_success_at,
            "last_failure_at": rec.last_failure_at,
            "cooldown_until_epoch": rec.cooldown_until_epoch,
            "cooldown_reason": rec.cooldown_reason,
            "reset_is_authoritative": rec.reset_is_authoritative,
            "billing_blocked": rec.billing_blocked,
            "auth_blocked": rec.auth_blocked,
        }

    def status_for(self, provider: str, model: str | None = None) -> dict[str, Any]:
        """Return effective runtime status merged across Redis (if active) and local state."""
        prov = provider.strip().lower()
        now = time.time()

        r = self._redis()
        if r is not None:
            billing = self._read_redis_json(r, provider_billing_key(prov))
            if billing and float(billing.get("reset_at_epoch") or 0.0) > now:
                return {
                    "available": False,
                    "status": "billing_blocked",
                    "reason": billing.get("reason") or "billing_blocked",
                    "cooldown_remaining_seconds": round(float(billing["reset_at_epoch"]) - now, 1),
                    "reset_at_epoch": float(billing["reset_at_epoch"]),
                    "reset_is_authoritative": bool(billing.get("reset_is_authoritative")),
                    "billing_blocked": True,
                    "auth_blocked": False,
                    "coordination_mode": "redis",
                }
            auth = self._read_redis_json(r, provider_auth_key(prov))
            if auth and float(auth.get("reset_at_epoch") or 0.0) > now:
                return {
                    "available": False,
                    "status": "authentication_failed",
                    "reason": auth.get("reason") or "authentication_failed",
                    "cooldown_remaining_seconds": round(float(auth["reset_at_epoch"]) - now, 1),
                    "reset_at_epoch": float(auth["reset_at_epoch"]),
                    "reset_is_authoritative": bool(auth.get("reset_is_authoritative")),
                    "billing_blocked": False,
                    "auth_blocked": True,
                    "coordination_mode": "redis",
                }
            if model:
                cd = self._read_redis_json(r, model_cooldown_key(prov, model))
                if cd and float(cd.get("reset_at_epoch") or 0.0) > now:
                    return {
                        "available": False,
                        "status": cd.get("status") or "temporarily_unavailable",
                        "reason": cd.get("reason") or cd.get("status") or "cooldown",
                        "limit_scope": cd.get("limit_scope") or "none",
                        "cooldown_remaining_seconds": round(float(cd["reset_at_epoch"]) - now, 1),
                        "reset_at_epoch": float(cd["reset_at_epoch"]),
                        "reset_is_authoritative": bool(cd.get("reset_is_authoritative")),
                        "billing_blocked": False,
                        "auth_blocked": False,
                        "coordination_mode": "redis",
                    }
            # Merge Redis model/provider health metrics if present
            m_data = self._read_redis_json(r, model_health_key(prov, model)) if model else None
            p_data = self._read_redis_json(r, provider_health_key(prov))
            src = m_data or p_data
            if src:
                return {
                    "available": True,
                    "status": "healthy" if (src.get("total_successes") or 0) > 0 else (src.get("state") or "unknown"),
                    "reason": "available",
                    "cooldown_remaining_seconds": 0.0,
                    "reset_at_epoch": None,
                    "reset_is_authoritative": False,
                    "last_success_at": src.get("last_success_at"),
                    "last_failure_at": src.get("last_failure_at"),
                    "last_error_category": src.get("last_error_category"),
                    "avg_latency_ms": src.get("avg_latency_ms"),
                    "billing_blocked": False,
                    "auth_blocked": False,
                    "coordination_mode": "redis",
                }

        # Local fallback evaluation
        with _HEALTH_LOCK:
            p_rec = self._records.get(prov)
            if p_rec and p_rec.billing_blocked and p_rec.cooldown_until_epoch > now:
                return {
                    "available": False,
                    "status": "billing_blocked",
                    "reason": "billing_blocked",
                    "cooldown_remaining_seconds": round(p_rec.cooldown_until_epoch - now, 1),
                    "reset_at_epoch": p_rec.cooldown_until_epoch,
                    "reset_is_authoritative": p_rec.reset_is_authoritative,
                    "last_success_at": p_rec.last_success_at,
                    "last_failure_at": p_rec.last_failure_at,
                    "last_error_category": p_rec.last_error_category,
                    "billing_blocked": True,
                    "auth_blocked": False,
                    "coordination_mode": "local_fallback",
                }
            if p_rec and p_rec.auth_blocked and p_rec.cooldown_until_epoch > now:
                return {
                    "available": False,
                    "status": "authentication_failed",
                    "reason": "authentication_failed",
                    "cooldown_remaining_seconds": round(p_rec.cooldown_until_epoch - now, 1),
                    "reset_at_epoch": p_rec.cooldown_until_epoch,
                    "reset_is_authoritative": p_rec.reset_is_authoritative,
                    "last_success_at": p_rec.last_success_at,
                    "last_failure_at": p_rec.last_failure_at,
                    "last_error_category": p_rec.last_error_category,
                    "billing_blocked": False,
                    "auth_blocked": True,
                    "coordination_mode": "local_fallback",
                }
            if model:
                m_rec = self._records.get(f"{prov}:{model}")
                if m_rec and m_rec.cooldown_until_epoch > now:
                    return {
                        "available": False,
                        "status": m_rec.state,
                        "reason": m_rec.cooldown_reason or m_rec.state,
                        "limit_scope": m_rec.last_limit_scope,
                        "cooldown_remaining_seconds": round(m_rec.cooldown_until_epoch - now, 1),
                        "reset_at_epoch": m_rec.cooldown_until_epoch,
                        "reset_is_authoritative": m_rec.reset_is_authoritative,
                        "last_success_at": m_rec.last_success_at,
                        "last_failure_at": m_rec.last_failure_at,
                        "last_error_category": m_rec.last_error_category,
                        "billing_blocked": False,
                        "auth_blocked": False,
                        "coordination_mode": "local_fallback",
                    }
            src_rec = (self._records.get(f"{prov}:{model}") if model else None) or p_rec
            if src_rec is not None:
                return {
                    "available": True,
                    "status": "healthy" if src_rec.total_successes > 0 else src_rec.state,
                    "reason": "available",
                    "cooldown_remaining_seconds": 0.0,
                    "reset_at_epoch": None,
                    "reset_is_authoritative": False,
                    "last_success_at": src_rec.last_success_at,
                    "last_failure_at": src_rec.last_failure_at,
                    "last_error_category": src_rec.last_error_category,
                    "avg_latency_ms": src_rec.avg_latency_ms,
                    "billing_blocked": False,
                    "auth_blocked": False,
                    "coordination_mode": "local_fallback",
                }
            return {
                "available": True,
                "status": "unknown",
                "reason": "available",
                "cooldown_remaining_seconds": 0.0,
                "reset_at_epoch": None,
                "reset_is_authoritative": False,
                "billing_blocked": False,
                "auth_blocked": False,
                "coordination_mode": "local_fallback",
            }

    def is_available(self, provider: str, model: str | None = None) -> bool:
        return bool(self.status_for(provider, model)["available"])

    def record_success(self, provider: str, latency_ms: float, model: str | None = None) -> None:
        prov = provider.strip().lower()
        now = time.time()
        with _HEALTH_LOCK:
            p_rec = self._entry(prov)
            p_rec.state = "healthy"
            p_rec.consecutive_failures = 0
            p_rec.total_successes += 1
            p_rec.last_success_at = now
            p_rec.cooldown_until_epoch = 0.0
            p_rec.cooldown_reason = ""
            p_rec.billing_blocked = False
            p_rec.auth_blocked = False
            p_rec.last_latency_ms = round(latency_ms, 2)
            p_rec.avg_latency_ms = (
                round(latency_ms, 2)
                if p_rec.avg_latency_ms is None
                else round(0.7 * p_rec.avg_latency_ms + 0.3 * latency_ms, 2)
            )
            p_snap = self._serialize(p_rec)

            m_snap = None
            if model:
                m_rec = self._entry(f"{prov}:{model}")
                m_rec.state = "healthy"
                m_rec.consecutive_failures = 0
                m_rec.total_successes += 1
                m_rec.last_success_at = now
                m_rec.cooldown_until_epoch = 0.0
                m_rec.cooldown_reason = ""
                m_rec.billing_blocked = False
                m_rec.auth_blocked = False
                m_rec.last_latency_ms = round(latency_ms, 2)
                m_rec.avg_latency_ms = (
                    round(latency_ms, 2)
                    if m_rec.avg_latency_ms is None
                    else round(0.7 * m_rec.avg_latency_ms + 0.3 * latency_ms, 2)
                )
                m_snap = self._serialize(m_rec)

        self._write_redis_health(
            provider=prov,
            model=model,
            provider_data=p_snap,
            model_data=m_snap,
            clear_billing=True,
            clear_auth=True,
            clear_cooldown=bool(model),
        )

    def record_failure(
        self,
        provider: str,
        category: str,
        *,
        model: str | None = None,
        limit_scope: str = "none",
        cooldown_seconds: float | None = None,
        reset_at_epoch: float | None = None,
        reset_is_authoritative: bool = False,
    ) -> None:
        prov = provider.strip().lower()
        now = time.time()
        provider_wide_block = category in {"authentication_failed", "billing_blocked"}

        with _HEALTH_LOCK:
            p_rec = self._entry(prov)
            p_rec.total_failures += 1
            p_rec.consecutive_failures += 1
            p_rec.last_failure_at = now
            p_rec.last_error_category = category
            p_rec.last_limit_scope = limit_scope

            m_rec = self._entry(f"{prov}:{model}") if model else None
            if m_rec is not None:
                m_rec.total_failures += 1
                m_rec.consecutive_failures += 1
                m_rec.last_failure_at = now
                m_rec.last_error_category = category
                m_rec.last_limit_scope = limit_scope

            consec = m_rec.consecutive_failures if m_rec is not None else p_rec.consecutive_failures
            cd, target_reset, auth, status_label = self._compute_cooldown(
                category,
                limit_scope=limit_scope,
                consecutive_failures=consec,
                cooldown_seconds=cooldown_seconds,
                reset_at_epoch=reset_at_epoch,
                reset_is_authoritative=reset_is_authoritative,
            )

            should_open_model = category in {
                "billing_blocked",
                "authentication_failed",
                "quota_exhausted",
                "rate_limited",
                "invalid_model",
            } or consec >= self._threshold

            billing_payload = None
            auth_payload = None
            cooldown_payload = None

            if provider_wide_block:
                p_rec.state = status_label
                p_rec.cooldown_until_epoch = target_reset
                p_rec.cooldown_reason = category
                p_rec.reset_is_authoritative = auth
                if category == "billing_blocked":
                    p_rec.billing_blocked = True
                    billing_payload = {
                        "reason": "billing_blocked",
                        "reset_at_epoch": target_reset,
                        "reset_is_authoritative": auth,
                        "updated_at": now,
                    }
                elif category == "authentication_failed":
                    p_rec.auth_blocked = True
                    auth_payload = {
                        "reason": "authentication_failed",
                        "reset_at_epoch": target_reset,
                        "reset_is_authoritative": auth,
                        "updated_at": now,
                    }

            if m_rec is not None and should_open_model:
                m_rec.state = status_label
                m_rec.cooldown_until_epoch = target_reset
                m_rec.cooldown_reason = f"{category}:{limit_scope}" if limit_scope != "none" else category
                m_rec.reset_is_authoritative = auth
                cooldown_payload = {
                    "status": status_label,
                    "reason": m_rec.cooldown_reason,
                    "category": category,
                    "limit_scope": limit_scope,
                    "reset_at_epoch": target_reset,
                    "reset_is_authoritative": auth,
                    "updated_at": now,
                }
            elif m_rec is None and should_open_model and not provider_wide_block:
                p_rec.state = status_label
                p_rec.cooldown_until_epoch = target_reset
                p_rec.cooldown_reason = category
                p_rec.reset_is_authoritative = auth

            p_snap = self._serialize(p_rec)
            m_snap = self._serialize(m_rec) if m_rec is not None else None

        self._write_redis_health(
            provider=prov,
            model=model,
            provider_data=p_snap,
            model_data=m_snap,
            cooldown_data=cooldown_payload,
            cooldown_ttl=int(max(1.0, cd)) if cooldown_payload else 0,
            billing_data=billing_payload,
            billing_ttl=int(max(60.0, cd)) if billing_payload else 0,
            auth_data=auth_payload,
            auth_ttl=int(max(60.0, cd)) if auth_payload else 0,
        )

    def record_router_metric(self, metric_name: str, amount: int = 1) -> None:
        r = self._redis()
        if r is None:
            return
        try:
            pipe = r.pipeline()
            pipe.hincrby(router_metrics_key(), metric_name, int(amount))
            pipe.expire(router_metrics_key(), 86400 * 7)
            pipe.execute()
        except Exception as exc:
            self._mark_redis_err(exc)

    def avg_latency_ms(self, provider: str, model: str | None = None) -> float:
        key = f"{provider.lower()}:{model}" if model else provider.lower()
        with _HEALTH_LOCK:
            rec = self._records.get(key) or self._records.get(provider.lower())
            return float(rec.avg_latency_ms) if rec and rec.avg_latency_ms is not None else 0.0

    def snapshot(self) -> dict[str, dict[str, Any]]:
        now = time.time()
        with _HEALTH_LOCK:
            out: dict[str, dict[str, Any]] = {}
            for key, rec in self._records.items():
                remaining = round(max(0.0, rec.cooldown_until_epoch - now), 1) if rec.cooldown_until_epoch > now else 0.0
                out[key] = {
                    "key": key,
                    "state": rec.state if remaining > 0 or rec.total_successes == 0 else "healthy",
                    "consecutive_failures": rec.consecutive_failures,
                    "total_successes": rec.total_successes,
                    "total_failures": rec.total_failures,
                    "last_error_category": rec.last_error_category,
                    "last_limit_scope": rec.last_limit_scope,
                    "last_latency_ms": rec.last_latency_ms,
                    "avg_latency_ms": rec.avg_latency_ms,
                    "last_success_at": rec.last_success_at,
                    "last_failure_at": rec.last_failure_at,
                    "cooldown_remaining_seconds": remaining,
                    "cooldown_reason": rec.cooldown_reason if remaining > 0 else "",
                    "reset_at_epoch": rec.cooldown_until_epoch if remaining > 0 else None,
                    "reset_is_authoritative": rec.reset_is_authoritative if remaining > 0 else False,
                    "billing_blocked": rec.billing_blocked and remaining > 0,
                    "auth_blocked": rec.auth_blocked and remaining > 0,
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
    """In-process + Redis shared usage accounting per provider+model."""

    def __init__(self, *, redis_manager: Any | None = None) -> None:
        self._redis_manager = redis_manager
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

        # Best-effort shared Redis counter for cross-worker visibility (PostgreSQL remains durable history).
        mgr = self._redis_manager or get_redis_manager()
        try:
            r = mgr.get_client()
            if r is not None:
                day_bucket = time.strftime("%Y%m%d", time.gmtime(now))
                rkey = usage_counter_key(key[0], key[1], day_bucket)
                pipe = r.pipeline()
                pipe.hincrby(rkey, "requests", 1)
                if error_category:
                    pipe.hincrby(rkey, "errors", 1)
                if p_tok > 0:
                    pipe.hincrby(rkey, "input_tokens", p_tok)
                if c_tok > 0:
                    pipe.hincrby(rkey, "output_tokens", c_tok)
                if t_tok > 0:
                    pipe.hincrby(rkey, "total_tokens", t_tok)
                pipe.expire(rkey, 86400 * 3)
                pipe.execute()
        except Exception as exc:
            try:
                mgr.mark_operation_failure(exc)
            except Exception:
                pass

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
    sleep_fn: Callable[[float], None] | None = None,
    allow_sleep: bool = False,
) -> Any:
    """Immediate-failover executor. Never sleeps inside the active request path unless explicitly requested."""
    last_exc: Exception | None = None
    for attempt in range(max(0, max_retries) + 1):
        try:
            return fn()
        except ClassifiedProviderError as exc:
            last_exc = exc
            if not allow_sleep or sleep_fn is None:
                # Immediate failover: let the router select another eligible model right away.
                raise
            if not exc.retryable or exc.category in {
                "authentication_failed",
                "billing_blocked",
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
