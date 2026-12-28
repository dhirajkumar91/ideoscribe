"""Centralized Redis / Upstash coordination client with TLS, single-DB support, and graceful fallback.

All Redis consumers in Ideoscribe (provider health, cooldowns, quota coordination,
router metrics, and research caching) must reuse this module rather than creating
ad-hoc Redis connections per request.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from research_core.config import CacheSettings, PlatformSettings

logger = logging.getLogger(__name__)

_ALLOWED_SCHEMES = frozenset({"redis", "rediss", "unix"})
_DEFAULT_RECONNECT_BACKOFF_SECONDS = 10.0

# Namespaced Redis key prefix shared by all LLM coordination structures.
LLM_KEY_PREFIX = "ideoscribe:llm"


class RedisConfigurationError(ValueError):
    """Raised when REDIS_URL or Redis timeout settings are malformed."""


def validate_redis_url(url: str, *, single_db: bool = True) -> dict[str, Any]:
    """Validate REDIS_URL syntax without ever logging or returning embedded credentials."""
    clean = (url or "").strip()
    if not clean:
        raise RedisConfigurationError("REDIS_URL is empty.")
    parsed = urlparse(clean)
    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise RedisConfigurationError(
            f"Unsupported REDIS_URL scheme '{scheme or 'missing'}'. Use redis://, rediss://, or unix://."
        )
    if scheme in {"redis", "rediss"} and not parsed.hostname:
        raise RedisConfigurationError("REDIS_URL is missing a hostname.")
    if scheme in {"redis", "rediss"} and parsed.port is not None and not (1 <= parsed.port <= 65535):
        raise RedisConfigurationError("REDIS_URL port must be between 1 and 65535.")

    db_index: int | None = None
    path = (parsed.path or "").strip("/")
    if scheme in {"redis", "rediss"} and path:
        if not path.isdigit():
            raise RedisConfigurationError("REDIS_URL database path must be a non-negative integer.")
        db_index = int(path)
        if single_db and db_index != 0:
            logger.warning(
                "REDIS_SINGLE_DB=true ignores non-zero Redis DB index=%d; targeting DB 0 for single-DB compatibility.",
                db_index,
            )
            db_index = 0

    return {
        "scheme": scheme,
        "tls": scheme == "rediss",
        "host": parsed.hostname or "",
        "port": parsed.port,
        "db": db_index if db_index is not None else 0,
    }


def provider_health_key(provider: str) -> str:
    return f"{LLM_KEY_PREFIX}:provider:{provider.strip().lower()}:health"


def provider_billing_key(provider: str) -> str:
    return f"{LLM_KEY_PREFIX}:provider:{provider.strip().lower()}:billing"


def provider_auth_key(provider: str) -> str:
    return f"{LLM_KEY_PREFIX}:provider:{provider.strip().lower()}:auth"


def model_health_key(provider: str, model: str) -> str:
    return f"{LLM_KEY_PREFIX}:model:{provider.strip().lower()}:{model.strip()}:health"


def model_cooldown_key(provider: str, model: str) -> str:
    return f"{LLM_KEY_PREFIX}:model:{provider.strip().lower()}:{model.strip()}:cooldown"


def model_quota_key(provider: str, model: str) -> str:
    return f"{LLM_KEY_PREFIX}:model:{provider.strip().lower()}:{model.strip()}:quota"


def usage_counter_key(provider: str, model: str, period: str) -> str:
    return f"{LLM_KEY_PREFIX}:usage:{provider.strip().lower()}:{model.strip()}:{period}"


def router_metrics_key() -> str:
    return f"{LLM_KEY_PREFIX}:router:metrics"


@dataclass
class _RedisState:
    configured: bool = False
    connected: bool = False
    degraded: bool = False
    single_db: bool = True
    tls: bool = False
    last_error_category: str | None = None
    last_checked_at: float | None = None
    next_retry_at: float = 0.0
    reconnect_attempts: int = 0


class RedisClientManager:
    """Thread-safe singleton connection pool manager with explicit degraded fallback."""

    def __init__(
        self,
        *,
        settings: CacheSettings | None = None,
        client_factory: Any | None = None,
        reconnect_backoff_seconds: float = _DEFAULT_RECONNECT_BACKOFF_SECONDS,
    ) -> None:
        self._explicit_settings = settings
        self._client_factory = client_factory
        self._reconnect_backoff = max(1.0, float(reconnect_backoff_seconds))
        self._lock = threading.Lock()
        self._client: Any | None = None
        self._active_url: str = ""
        self._state = _RedisState()

    def _settings(self) -> CacheSettings:
        if self._explicit_settings is not None:
            return self._explicit_settings
        return PlatformSettings.from_env().cache

    def _build_client(self, cfg: CacheSettings) -> Any:
        meta = validate_redis_url(cfg.redis_url, single_db=cfg.single_db)
        if self._client_factory is not None:
            return self._client_factory(cfg, meta)
        try:
            import redis
        except ImportError as exc:
            raise ModuleNotFoundError("redis package is not installed") from exc

        kwargs: dict[str, Any] = {
            "decode_responses": True,
            "socket_timeout": cfg.socket_timeout_seconds,
            "socket_connect_timeout": cfg.socket_connect_timeout_seconds,
            "health_check_interval": 30,
            "retry_on_timeout": False,
        }
        if cfg.single_db and meta["scheme"] in {"redis", "rediss"}:
            kwargs["db"] = 0
        if meta["tls"]:
            kwargs["ssl_cert_reqs"] = "required"
        return redis.Redis.from_url(cfg.redis_url, **kwargs)

    def _is_production(self) -> bool:
        envs = [
            os.getenv(k, "").strip().lower()
            for k in ("APP_ENV", "ENVIRONMENT", "TOPICDOC_ENV", "NODE_ENV")
            if os.getenv(k, "").strip()
        ]
        return any(val in {"prod", "production"} for val in envs)

    def get_client(self, *, force_reconnect: bool = False) -> Any | None:
        """Return shared Redis client if healthy/available, else None (explicit local fallback)."""
        cfg = self._settings()
        if not cfg.redis_url:
            with self._lock:
                self._state.configured = False
                self._state.connected = False
                self._state.degraded = False
                self._state.single_db = cfg.single_db
                self._state.tls = False
                self._state.last_error_category = None
                self._client = None
                self._active_url = ""
            return None

        # Validate malformed URLs immediately and explicitly.
        meta = validate_redis_url(cfg.redis_url, single_db=cfg.single_db)
        now = time.monotonic()

        with self._lock:
            url_changed = self._active_url != cfg.redis_url
            if (
                not force_reconnect
                and not url_changed
                and self._client is not None
                and self._state.connected
            ):
                return self._client

            if not force_reconnect and not url_changed and now < self._state.next_retry_at:
                return None

            self._state.configured = True
            self._state.single_db = cfg.single_db
            self._state.tls = bool(meta["tls"])
            self._state.last_checked_at = time.time()
            self._state.reconnect_attempts += 1

            try:
                if self._client is None or url_changed or force_reconnect:
                    if self._client is not None:
                        try:
                            self._client.close()
                        except Exception:
                            pass
                    self._client = self._build_client(cfg)
                    self._active_url = cfg.redis_url
                self._client.ping()
                was_degraded = self._state.degraded
                self._state.connected = True
                self._state.degraded = False
                self._state.last_error_category = None
                self._state.next_retry_at = 0.0
                if was_degraded:
                    logger.info(
                        "redis_coordination=reconnected tls=%s single_db=%s",
                        self._state.tls,
                        self._state.single_db,
                    )
                else:
                    logger.info(
                        "redis_coordination=connected tls=%s single_db=%s",
                        self._state.tls,
                        self._state.single_db,
                    )
                return self._client
            except Exception as exc:  # noqa: BLE001 - degrade safely unless caller validates explicitly
                self._state.connected = False
                self._state.degraded = True
                self._state.last_error_category = type(exc).__name__
                self._state.next_retry_at = now + self._reconnect_backoff
                logger.warning(
                    "redis_coordination=degraded fallback=local_in_process category=%s tls=%s single_db=%s retry_in_s=%.1f",
                    type(exc).__name__,
                    self._state.tls,
                    self._state.single_db,
                    self._reconnect_backoff,
                )
                return None

    def mark_operation_failure(self, exc: Exception) -> None:
        """Record a runtime Redis operation error so coordination degrades gracefully and retries cleanly."""
        with self._lock:
            if not self._state.degraded:
                logger.warning(
                    "redis_coordination=degraded fallback=local_in_process category=%s",
                    type(exc).__name__,
                )
            self._state.connected = False
            self._state.degraded = True
            self._state.last_error_category = type(exc).__name__
            self._state.last_checked_at = time.time()
            self._state.next_retry_at = time.monotonic() + self._reconnect_backoff

    def validate_startup(self) -> dict[str, Any]:
        """Validate Redis configuration and connectivity non-blockingly at app startup."""
        cfg = self._settings()
        if not cfg.redis_url:
            if self._is_production():
                logger.warning(
                    "redis_coordination=disabled env=production note=shared_provider_state_requires_redis_url"
                )
            else:
                logger.info("redis_coordination=disabled mode=local_fallback reason=REDIS_URL_unset")
            return self.status_snapshot()
        # Raises RedisConfigurationError for malformed URLs cleanly.
        validate_redis_url(cfg.redis_url, single_db=cfg.single_db)
        self.get_client(force_reconnect=True)
        return self.status_snapshot()

    def status_snapshot(self) -> dict[str, Any]:
        cfg = self._settings()
        with self._lock:
            if not cfg.redis_url:
                status = "disabled"
                mode = "local_fallback"
            elif self._state.connected:
                status = "connected"
                mode = "redis"
            else:
                status = "degraded"
                mode = "local_fallback"
            return {
                "configured": bool(cfg.redis_url),
                "status": status,
                "mode": mode,
                "tls": self._state.tls or cfg.redis_url.lower().startswith("rediss://"),
                "single_db": cfg.single_db,
                "socket_timeout_seconds": cfg.socket_timeout_seconds,
                "socket_connect_timeout_seconds": cfg.socket_connect_timeout_seconds,
                "last_error_category": self._state.last_error_category,
                "last_checked_at": self._state.last_checked_at,
                "reconnect_attempts": self._state.reconnect_attempts,
            }

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None
            self._active_url = ""
            self._state.connected = False
            logger.info("redis_coordination=closed")


_DEFAULT_MANAGER_LOCK = threading.Lock()
_DEFAULT_MANAGER: RedisClientManager | None = None


def get_redis_manager(*, reset: bool = False) -> RedisClientManager:
    global _DEFAULT_MANAGER
    with _DEFAULT_MANAGER_LOCK:
        if _DEFAULT_MANAGER is None or reset:
            if _DEFAULT_MANAGER is not None:
                _DEFAULT_MANAGER.close()
            _DEFAULT_MANAGER = RedisClientManager()
        return _DEFAULT_MANAGER


def get_redis_client(*, force_reconnect: bool = False) -> Any | None:
    return get_redis_manager().get_client(force_reconnect=force_reconnect)


def close_redis_client() -> None:
    global _DEFAULT_MANAGER
    with _DEFAULT_MANAGER_LOCK:
        if _DEFAULT_MANAGER is not None:
            _DEFAULT_MANAGER.close()
            _DEFAULT_MANAGER = None
