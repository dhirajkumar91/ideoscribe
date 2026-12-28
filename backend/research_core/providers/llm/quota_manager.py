"""Quota manager and bounded concurrency guard backed by shared Redis coordination.

Coordinates RPM, RPD, TPM, TPD, header-reported remaining quotas separately from
local estimates, cooldown windows with authoritative vs estimated reset timestamps,
and reuses the centralized RedisClientManager (degrading cleanly to local state).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

from research_core.redis_client import get_redis_manager, model_cooldown_key, model_quota_key

logger = logging.getLogger(__name__)


@dataclass
class ProviderQuotaState:
    provider: str
    model: str
    estimated_rpm: int = 0
    estimated_rpd: int = 0
    estimated_tpm: int = 0
    estimated_tpd: int = 0
    confirmed_remaining_requests: int | None = None
    confirmed_remaining_tokens: int | None = None
    confirmed_reset_seconds: float | None = None
    cooldown_until_epoch: float = 0.0
    cooldown_reason: str = ""
    reset_is_authoritative: bool = False
    active_concurrency: int = 0
    max_concurrency: int = 2


class ProviderQuotaManager:
    """Thread-safe quota tracker & semaphore pool coordinated across workers via Redis."""

    def __init__(
        self,
        *,
        free_tier_only: bool = True,
        allow_paid_requests: bool = False,
        default_cooldown_seconds: float = 300.0,
        redis_manager: Any | None = None,
    ) -> None:
        self.free_tier_only = free_tier_only
        self.allow_paid_requests = False if free_tier_only else allow_paid_requests
        self.default_cooldown_seconds = max(5.0, float(default_cooldown_seconds))
        self._redis_manager = redis_manager
        self._lock = threading.Lock()
        self._req_minute: dict[tuple[str, str], deque[float]] = {}
        self._req_day: dict[tuple[str, str], deque[float]] = {}
        self._tok_minute: dict[tuple[str, str], deque[tuple[float, int]]] = {}
        self._tok_day: dict[tuple[str, str], deque[tuple[float, int]]] = {}
        self._confirmed: dict[tuple[str, str], dict[str, Any]] = {}
        # (reset_at_epoch, reason, is_authoritative)
        self._cooldowns: dict[tuple[str, str], tuple[float, str, bool]] = {}
        self._semaphores: dict[str, threading.BoundedSemaphore] = {}
        self._max_conc: dict[str, int] = {}
        self._active: dict[str, int] = {}

    def _get_redis(self) -> Any | None:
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

    def configure_concurrency(self, provider: str, max_concurrent: int) -> None:
        prov = provider.lower()
        limit = max(1, int(max_concurrent))
        with self._lock:
            if self._max_conc.get(prov) != limit:
                self._max_conc[prov] = limit
                self._semaphores[prov] = threading.BoundedSemaphore(limit)
                self._active.setdefault(prov, 0)

    def acquire_slot(self, provider: str, max_concurrent: int = 2, timeout: float = 0.05) -> bool:
        """Fast non-blocking/short-timeout slot grab so saturated providers fail over immediately."""
        prov = provider.lower()
        with self._lock:
            if prov not in self._semaphores:
                limit = max(1, int(max_concurrent))
                self._max_conc[prov] = limit
                self._semaphores[prov] = threading.BoundedSemaphore(limit)
                self._active[prov] = 0
            sem = self._semaphores[prov]
        acquired = sem.acquire(timeout=max(0.0, timeout))
        if acquired:
            with self._lock:
                self._active[prov] = self._active.get(prov, 0) + 1
        return acquired

    def release_slot(self, provider: str) -> None:
        prov = provider.lower()
        with self._lock:
            sem = self._semaphores.get(prov)
            if prov in self._active:
                self._active[prov] = max(0, self._active[prov] - 1)
        if sem is not None:
            try:
                sem.release()
            except ValueError:
                pass

    def _prune(self, dq: deque, cutoff: float, with_tokens: bool = False) -> None:
        while dq:
            ts = dq[0][0] if with_tokens else dq[0]
            if ts < cutoff:
                dq.popleft()
            else:
                break

    def record_request(
        self,
        provider: str,
        model: str,
        *,
        tokens: int = 0,
        response_headers: dict[str, Any] | None = None,
    ) -> None:
        key = (provider.lower(), model)
        now = time.time()
        conf_update: dict[str, Any] = {}
        with self._lock:
            self._req_minute.setdefault(key, deque()).append(now)
            self._req_day.setdefault(key, deque()).append(now)
            self._tok_minute.setdefault(key, deque()).append((now, max(0, int(tokens))))
            self._tok_day.setdefault(key, deque()).append((now, max(0, int(tokens))))
            self._prune(self._req_minute[key], now - 60.0)
            self._prune(self._req_day[key], now - 86400.0)
            self._prune(self._tok_minute[key], now - 60.0, with_tokens=True)
            self._prune(self._tok_day[key], now - 86400.0, with_tokens=True)

            if response_headers:
                hdrs = {str(k).lower(): str(v) for k, v in response_headers.items()}
                conf = self._confirmed.setdefault(key, {})
                for h_name, dst in (
                    ("x-ratelimit-remaining-requests", "remaining_requests"),
                    ("x-ratelimit-remaining-tokens", "remaining_tokens"),
                ):
                    if h_name in hdrs:
                        try:
                            conf[dst] = int(hdrs[h_name])
                        except ValueError:
                            pass
                if "retry-after" in hdrs:
                    try:
                        conf["reset_seconds"] = float(hdrs["retry-after"])
                    except ValueError:
                        pass
                conf_update = dict(conf)

        r = self._get_redis()
        if r is not None:
            try:
                qkey = model_quota_key(key[0], key[1])
                pipe = r.pipeline()
                pipe.hincrby(qkey, "requests_total", 1)
                if tokens > 0:
                    pipe.hincrby(qkey, "tokens_total", int(tokens))
                if conf_update.get("remaining_requests") is not None:
                    pipe.hset(qkey, "remaining_requests", int(conf_update["remaining_requests"]))
                if conf_update.get("remaining_tokens") is not None:
                    pipe.hset(qkey, "remaining_tokens", int(conf_update["remaining_tokens"]))
                pipe.expire(qkey, 86400 * 2)
                pipe.execute()
            except Exception as exc:
                self._mark_redis_err(exc)

    def mark_exhausted(
        self,
        provider: str,
        model: str,
        *,
        cooldown_seconds: float | None = None,
        reset_at_epoch: float | None = None,
        reason: str = "quota_exhausted",
        limit_scope: str = "quota",
        reset_is_authoritative: bool = False,
    ) -> None:
        key = (provider.lower(), model)
        now = time.time()
        if reset_at_epoch is not None and reset_at_epoch > now:
            until = float(reset_at_epoch)
            cd = until - now
        else:
            cd = cooldown_seconds if cooldown_seconds is not None else self.default_cooldown_seconds
            cd = max(1.0, float(cd))
            until = now + cd
        with self._lock:
            self._cooldowns[key] = (until, reason, reset_is_authoritative)

        r = self._get_redis()
        if r is not None:
            try:
                payload = {
                    "status": "rate_limited" if "rate" in reason else "quota_exhausted",
                    "reason": reason,
                    "limit_scope": limit_scope,
                    "reset_at_epoch": until,
                    "reset_is_authoritative": reset_is_authoritative,
                    "updated_at": now,
                }
                r.set(model_cooldown_key(key[0], key[1]), json.dumps(payload), ex=max(1, int(cd)))
            except Exception as exc:
                self._mark_redis_err(exc)

    def has_quota(self, provider: str, model: str) -> bool:
        key = (provider.lower(), model)
        now = time.time()

        r = self._get_redis()
        if r is not None:
            try:
                raw_cd = r.get(model_cooldown_key(key[0], key[1]))
                if raw_cd:
                    data = json.loads(raw_cd) if isinstance(raw_cd, str) else raw_cd
                    if isinstance(data, dict) and float(data.get("reset_at_epoch") or 0.0) > now:
                        return False
                rem = r.hget(model_quota_key(key[0], key[1]), "remaining_requests")
                if rem is not None:
                    try:
                        if int(rem) <= 0:
                            # Allow recovery if local cooldown already expired and reset wasn't active.
                            if not raw_cd:
                                pass
                            else:
                                return False
                    except ValueError:
                        pass
            except Exception as exc:
                self._mark_redis_err(exc)

        with self._lock:
            cd = self._cooldowns.get(key)
            if cd is not None:
                if now < cd[0]:
                    return False
                self._cooldowns.pop(key, None)
            conf = self._confirmed.get(key) or {}
            if conf.get("remaining_requests") is not None and conf["remaining_requests"] <= 0:
                return False
            return True

    def status_snapshot(self) -> list[dict[str, Any]]:
        now_wall = time.time()
        coord_mode = "redis" if self._get_redis() is not None else "local_fallback"
        with self._lock:
            all_keys = set(self._req_day.keys()) | set(self._confirmed.keys()) | set(self._cooldowns.keys())
            items: list[dict[str, Any]] = []
            for key in sorted(all_keys):
                rm = self._req_minute.get(key, deque())
                rd = self._req_day.get(key, deque())
                tm = self._tok_minute.get(key, deque())
                td = self._tok_day.get(key, deque())
                self._prune(rm, now_wall - 60.0)
                self._prune(rd, now_wall - 86400.0)
                self._prune(tm, now_wall - 60.0, with_tokens=True)
                self._prune(td, now_wall - 86400.0, with_tokens=True)
                conf = self._confirmed.get(key) or {}
                cd = self._cooldowns.get(key)
                cd_rem = round(max(0.0, cd[0] - now_wall), 1) if cd and cd[0] > now_wall else 0.0
                items.append(
                    {
                        "provider": key[0],
                        "model": key[1],
                        "estimated_rpm": len(rm),
                        "estimated_rpd": len(rd),
                        "estimated_tpm": sum(t for _, t in tm),
                        "estimated_tpd": sum(t for _, t in td),
                        "confirmed_remaining_requests": conf.get("remaining_requests"),
                        "confirmed_remaining_tokens": conf.get("remaining_tokens"),
                        "confirmed_reset_seconds": conf.get("reset_seconds"),
                        "cooldown_remaining_seconds": cd_rem,
                        "cooldown_reason": cd[1] if cd and cd_rem > 0 else "",
                        "reset_at_epoch": cd[0] if cd and cd_rem > 0 else None,
                        "reset_is_authoritative": cd[2] if cd and cd_rem > 0 else False,
                        "active_concurrency": self._active.get(key[0], 0),
                        "max_concurrency": self._max_conc.get(key[0]),
                        "coordination_mode": coord_mode,
                    }
                )
            return items
