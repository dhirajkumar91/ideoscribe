"""Quota manager and bounded concurrency guard for free-tier-safe multi-provider execution.

Coordinates RPM, RPD, TPM, TPD, header-reported remaining quotas separately from
local estimates, cooldown windows on 429/daily quota exhaustion, and optional Redis
backing (falling back safely to an in-process coordinator when Redis is absent;
in-process limits apply per Python process only).
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ProviderQuotaState:
    provider: str
    model: str
    estimated_rpm: int = 0
    estimated_rpd: int = 0
    estimated_tpm: int = 0
    estimated_tpd: int = 0
    # Header-confirmed fields stay None unless actually returned by provider headers.
    confirmed_remaining_requests: int | None = None
    confirmed_remaining_tokens: int | None = None
    confirmed_reset_seconds: float | None = None
    cooldown_until: float = 0.0
    cooldown_reason: str = ""
    active_concurrency: int = 0
    max_concurrency: int = 2


class ProviderQuotaManager:
    """Thread-safe quota tracker & semaphore pool across LLM providers."""

    def __init__(
        self,
        *,
        free_tier_only: bool = True,
        allow_paid_requests: bool = False,
        default_cooldown_seconds: float = 300.0,
    ) -> None:
        self.free_tier_only = free_tier_only
        self.allow_paid_requests = False if free_tier_only else allow_paid_requests
        self.default_cooldown_seconds = max(5.0, float(default_cooldown_seconds))
        self._lock = threading.Lock()
        self._req_minute: dict[tuple[str, str], deque[float]] = {}
        self._req_day: dict[tuple[str, str], deque[float]] = {}
        self._tok_minute: dict[tuple[str, str], deque[tuple[float, int]]] = {}
        self._tok_day: dict[tuple[str, str], deque[tuple[float, int]]] = {}
        self._confirmed: dict[tuple[str, str], dict[str, Any]] = {}
        self._cooldowns: dict[tuple[str, str], tuple[float, str]] = {}
        self._semaphores: dict[str, threading.BoundedSemaphore] = {}
        self._max_conc: dict[str, int] = {}
        self._active: dict[str, int] = {}
        self._redis_client: Any | None = None
        self._redis_checked = False

    def _get_redis(self) -> Any | None:
        if self._redis_checked:
            return self._redis_client
        self._redis_checked = True
        url = os.getenv("REDIS_URL", "").strip()
        if not url:
            return None
        try:
            import redis

            client = redis.Redis.from_url(url, socket_connect_timeout=1.5, socket_timeout=1.5)
            client.ping()
            self._redis_client = client
        except Exception:
            logger.info("Redis unavailable for quota coordination; using local in-process coordinator.")
            self._redis_client = None
        return self._redis_client

    def configure_concurrency(self, provider: str, max_concurrent: int) -> None:
        prov = provider.lower()
        limit = max(1, int(max_concurrent))
        with self._lock:
            if self._max_conc.get(prov) != limit:
                self._max_conc[prov] = limit
                self._semaphores[prov] = threading.BoundedSemaphore(limit)
                self._active.setdefault(prov, 0)

    def acquire_slot(self, provider: str, max_concurrent: int = 2, timeout: float = 30.0) -> bool:
        prov = provider.lower()
        with self._lock:
            if prov not in self._semaphores:
                limit = max(1, int(max_concurrent))
                self._max_conc[prov] = limit
                self._semaphores[prov] = threading.BoundedSemaphore(limit)
                self._active[prov] = 0
            sem = self._semaphores[prov]
        acquired = sem.acquire(timeout=timeout)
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

        r = self._get_redis()
        if r is not None:
            try:
                rkey = f"ideoscribe:quota:{key[0]}:{key[1]}:{int(now // 60)}"
                pipe = r.pipeline()
                pipe.incrby(rkey, 1)
                pipe.expire(rkey, 120)
                pipe.execute()
            except Exception:
                pass

    def mark_exhausted(
        self,
        provider: str,
        model: str,
        *,
        cooldown_seconds: float | None = None,
        reason: str = "quota_exhausted",
    ) -> None:
        key = (provider.lower(), model)
        cd = cooldown_seconds if cooldown_seconds is not None else self.default_cooldown_seconds
        until = time.monotonic() + max(5.0, float(cd))
        with self._lock:
            self._cooldowns[key] = (until, reason)

    def has_quota(self, provider: str, model: str) -> bool:
        key = (provider.lower(), model)
        now = time.monotonic()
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
        now_mono = time.monotonic()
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
                cd_rem = round(max(0.0, cd[0] - now_mono), 1) if cd and cd[0] > now_mono else 0.0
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
                        "active_concurrency": self._active.get(key[0], 0),
                        "max_concurrency": self._max_conc.get(key[0]),
                        "coordination_mode": "redis" if self._redis_client is not None else "in_process",
                    }
                )
            return items
