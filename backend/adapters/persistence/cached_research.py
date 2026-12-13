"""Optional Redis read-through cache around the PostgreSQL source of truth."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import logging
import os
from typing import Any, Callable
from functools import lru_cache

logger = logging.getLogger(__name__)


def _cache_key(kind: str, identity: Any) -> str:
    encoded = json.dumps(identity, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return f"topicdoc:research:v1:{kind}:{digest}"


class RedisResearchCache:
    """Small JSON cache with bounded TTL, safe logging, and a Redis lock."""

    def __init__(self, client: Any | None = None, *, ttl_seconds: int | None = None) -> None:
        self.ttl_seconds = max(1, int(ttl_seconds or os.getenv("RESEARCH_CACHE_TTL_SECONDS", "3600")))
        self.client = client
        if self.client is None:
            url = os.getenv("REDIS_URL", "").strip()
            if url:
                try:
                    from redis import Redis
                    self.client = Redis.from_url(url, decode_responses=True, socket_connect_timeout=0.5, socket_timeout=0.5)
                except Exception as exc:
                    logger.warning("Research Redis cache unavailable category=%s", type(exc).__name__)

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def get(self, key: str) -> Any | None:
        if self.client is None:
            return None
        try:
            payload = self.client.get(key)
            return json.loads(payload) if payload is not None else None
        except Exception as exc:
            logger.warning("Research Redis cache read failed category=%s", type(exc).__name__)
            return None

    def set(self, key: str, value: Any) -> None:
        if self.client is None:
            return
        try:
            self.client.set(key, json.dumps(value, ensure_ascii=False, separators=(",", ":")), ex=self.ttl_seconds)
        except Exception as exc:
            logger.warning("Research Redis cache write failed category=%s", type(exc).__name__)

    def delete(self, key: str) -> None:
        if self.client is None:
            return
        try:
            self.client.delete(key)
        except Exception as exc:
            logger.warning("Research Redis cache invalidation failed category=%s", type(exc).__name__)

    @contextmanager
    def lock(self, key: str):
        if self.client is None:
            raise ConnectionError("Redis is not configured")
        lock = self.client.lock(f"{key}:lock", timeout=180, blocking_timeout=120, thread_local=False)
        acquired = lock.acquire()
        if not acquired:
            raise TimeoutError("Timed out waiting for an identical research operation")
        try:
            yield
        finally:
            try:
                lock.release()
            except Exception as exc:
                logger.warning("Research Redis lock release failed category=%s", type(exc).__name__)


class CachedAnalysisRepository:
    """Read-through Redis cache; all saves and fallback reads use the delegate."""

    def __init__(self, repository: Any, cache: RedisResearchCache | None = None) -> None:
        self.repository = repository
        self.cache = cache or RedisResearchCache()

    @property
    def backend_name(self) -> str:
        configured = getattr(self.repository, "backend_name", None)
        if configured:
            return configured
        return {
            "JSONFileRepository": "json",
            "PostgresResearchRepository": "postgres",
        }.get(type(self.repository).__name__, "host-provided")

    @property
    def backend_name(self) -> str:
        return getattr(self.repository, "backend_name", type(self.repository).__name__)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.repository, name)

    def _lookup(self, kind: str, identity: Any, producer: Callable[[], Any]) -> Any:
        key = _cache_key(kind, identity)
        value = self.cache.get(key)
        if value is not None:
            logger.info("Research cache hit operation=%s key=%s", kind, key.rsplit(":", 1)[-1][:12])
            return value
        logger.info("Research cache miss operation=%s key=%s", kind, key.rsplit(":", 1)[-1][:12])
        value = producer()
        if value is not None:
            self.cache.set(key, value)
        return value

    def get_paper_analysis(self, analysis_id: str):
        return self._lookup("paper-id", analysis_id, lambda: self.repository.get_paper_analysis(analysis_id))

    def get_gap_analysis(self, report_id: str):
        return self._lookup("gap-id", report_id, lambda: self.repository.get_gap_analysis(report_id))

    def get_comparison(self, report_id: str):
        return self._lookup("comparison-id", report_id, lambda: self.repository.get_comparison(report_id))

    def find_paper_analysis(self, source_sha256: str, *, model=None, prompt_version=None):
        identity = [source_sha256, model, prompt_version]
        return self._lookup("paper", identity, lambda: self.repository.find_paper_analysis(
            source_sha256, model=model, prompt_version=prompt_version
        ))

    def find_gap_analysis(self, source_analysis_ids, configuration, *, model=None, prompt_version="research-gap-v2"):
        identity = [sorted(map(str, source_analysis_ids)), configuration, model, prompt_version]
        return self._lookup("gap", identity, lambda: self.repository.find_gap_analysis(
            source_analysis_ids, configuration, model=model, prompt_version=prompt_version
        ))

    def find_comparison(self, source_analysis_ids, *, model=None, prompt_version="cross-paper-comparison-v1"):
        identity = [sorted(map(str, source_analysis_ids)), model, prompt_version]
        return self._lookup("comparison", identity, lambda: self.repository.find_comparison(
            source_analysis_ids, model=model, prompt_version=prompt_version
        ))

    def _save(self, kind: str, payload: dict[str, Any], save: Callable[[dict[str, Any]], str]):
        identifier = save(payload)
        metadata = payload.setdefault("metadata", {})
        if isinstance(metadata, dict):
            metadata["analysis_id"] = str(identifier)
        self.cache.set(_cache_key(f"{kind}-id", identifier), payload)
        return identifier

    def save_paper_analysis(self, value):
        return self._save("paper", value, self.repository.save_paper_analysis)

    def save_gap_analysis(self, value):
        return self._save("gap", value, self.repository.save_gap_analysis)

    def save_comparison(self, value):
        return self._save("comparison", value, self.repository.save_comparison)

    @contextmanager
    def generation_lock(self, identity: str):
        key = _cache_key("generation", identity)
        if self.cache.enabled:
            try:
                with self.cache.lock(key):
                    yield
                return
            except TimeoutError:
                raise
            except ConnectionError:
                # A lost/unavailable Redis cache must not block research. The
                # PostgreSQL adapter provides cross-process advisory locking.
                logger.warning("Research cache lock unavailable; using PostgreSQL lock")
            except Exception as exc:
                logger.warning("Research cache lock failed category=%s; using PostgreSQL lock", type(exc).__name__)
        lock = getattr(self.repository, "generation_lock", None)
        if callable(lock):
            with lock(identity):
                yield
        else:
            # Non-PostgreSQL test/host repositories remain usable; their save
            # contract is still responsible for durable idempotency.
            yield


def build_cached_repository(repository: Any) -> CachedAnalysisRepository:
    return CachedAnalysisRepository(repository, _shared_cache())


@lru_cache(maxsize=1)
def _shared_cache() -> RedisResearchCache:
    return RedisResearchCache()
