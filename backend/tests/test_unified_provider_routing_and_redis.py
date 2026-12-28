"""Comprehensive Phase 8 tests for Unified AI Provider Routing, Redis Coordination, Failover & Diagnostics."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import api.routes.gap_development as gap_dev_routes
import api.routes.gap_investigation as gap_inv_routes
import api.routes.orchestration as orch_routes
import api.routes.research_lifecycle as lifecycle_routes
import auth.dependencies as auth_deps
from main import app
from research_core.config import CacheSettings
from research_core.exceptions import ProviderConfigurationError
from research_core.providers.llm import (
    ClassifiedProviderError,
    GeminiProvider,
    LLMResponse,
    ProviderRegistry,
    RoleBasedModelRouter,
    RoutedLLMProvider,
    classify_http_failure,
    get_routed_llm_provider,
)
from research_core.providers.llm.gemini import reset_provider_health
from research_core.providers.llm.provider_health import ProviderHealthTracker, execute_with_retry
from research_core.providers.llm.routed_provider import RoutedLLMProvider as _RoutedCls
from research_core.redis_client import (
    RedisClientManager,
    RedisConfigurationError,
    model_cooldown_key,
    provider_billing_key,
    validate_redis_url,
)


class _FakePipeline:
    def __init__(self, store: _FakeRedis) -> None:
        self._store = store
        self._ops: list[tuple[str, tuple, dict]] = []

    def set(self, *args, **kwargs):
        self._ops.append(("set", args, kwargs))
        return self

    def delete(self, *args, **kwargs):
        self._ops.append(("delete", args, kwargs))
        return self

    def hincrby(self, *args, **kwargs):
        self._ops.append(("hincrby", args, kwargs))
        return self

    def hset(self, *args, **kwargs):
        self._ops.append(("hset", args, kwargs))
        return self

    def expire(self, *args, **kwargs):
        self._ops.append(("expire", args, kwargs))
        return self

    def execute(self):
        results = []
        for op, args, kwargs in self._ops:
            results.append(getattr(self._store, op)(*args, **kwargs))
        self._ops.clear()
        return results


class _FakeRedis:
    """In-memory Redis double supporting TTL expiration, hashes, pipelines, and simulated outages."""

    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.ttls: dict[str, float] = {}
        self.down = False

    def _check_alive(self) -> None:
        if self.down:
            raise ConnectionError("Simulated Redis outage")

    def _evict_if_expired(self, key: str) -> None:
        exp = self.ttls.get(key)
        if exp is not None and time.time() >= exp:
            self.kv.pop(key, None)
            self.hashes.pop(key, None)
            self.ttls.pop(key, None)

    def ping(self) -> bool:
        self._check_alive()
        return True

    def get(self, key: str) -> str | None:
        self._check_alive()
        self._evict_if_expired(key)
        return self.kv.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self._check_alive()
        self.kv[key] = value
        if ex is not None:
            self.ttls[key] = time.time() + float(ex)
        return True

    def delete(self, key: str) -> int:
        self._check_alive()
        self.ttls.pop(key, None)
        existed = key in self.kv or key in self.hashes
        self.kv.pop(key, None)
        self.hashes.pop(key, None)
        return 1 if existed else 0

    def hincrby(self, key: str, field: str, amount: int = 1) -> int:
        self._check_alive()
        self._evict_if_expired(key)
        h = self.hashes.setdefault(key, {})
        val = int(h.get(field, "0")) + int(amount)
        h[field] = str(val)
        return val

    def hset(self, key: str, field: str, value: Any) -> int:
        self._check_alive()
        self._evict_if_expired(key)
        self.hashes.setdefault(key, {})[field] = str(value)
        return 1

    def hget(self, key: str, field: str) -> str | None:
        self._check_alive()
        self._evict_if_expired(key)
        return self.hashes.get(key, {}).get(field)

    def expire(self, key: str, seconds: int) -> bool:
        self._check_alive()
        self.ttls[key] = time.time() + float(seconds)
        return True

    def pipeline(self) -> _FakePipeline:
        return _FakePipeline(self)

    def close(self) -> None:
        return None


def _configure_fake_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_001")
    monkeypatch.setenv("SAMBANOVA_API_KEY", "sn_fake_test_key_001")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-fake_test_key_001")
    monkeypatch.setenv("OPENROUTER_FAST_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.AbFakeTestGeminiKey001")
    monkeypatch.setenv("LLM_FREE_TIER_ONLY", "true")


# ---- 1. Redis Coordination, TLS, Single-DB, Multi-Worker & Graceful Fallback ----
def test_redis_url_validation_and_single_db():
    meta_tls = validate_redis_url("rediss://default:secret@example.upstash.io:6379/2", single_db=True)
    assert meta_tls["tls"] is True
    assert meta_tls["db"] == 0  # Enforced DB 0 for single-DB compatibility

    with pytest.raises(RedisConfigurationError):
        validate_redis_url("http://not-redis.local:6379")
    with pytest.raises(RedisConfigurationError):
        validate_redis_url("rediss://")


def test_redis_shared_multi_worker_health_ttl_degradation_and_reconnect():
    fake_redis = _FakeRedis()
    cfg = CacheSettings(
        redis_url="rediss://default:supersecret@fake.upstash.io:6379/0",
        single_db=True,
        socket_timeout_seconds=5.0,
        socket_connect_timeout_seconds=5.0,
    )
    mgr = RedisClientManager(
        settings=cfg,
        client_factory=lambda _c, _m: fake_redis,
        reconnect_backoff_seconds=0.05,
    )
    assert mgr.validate_startup()["status"] == "connected"

    # Worker 1 & Worker 2 share state through Redis
    worker1 = ProviderHealthTracker(redis_manager=mgr)
    worker2 = ProviderHealthTracker(redis_manager=mgr)

    worker1.record_failure(
        "groq",
        "quota_exhausted",
        model="qwen/qwen3.8-27b",
        limit_scope="daily",
        cooldown_seconds=7200.0,
        reset_is_authoritative=True,
    )
    # Unrelated model on same provider stays eligible
    assert worker2.is_available("groq", "openai/gpt-oss-120b") is True
    # Exhausted model is blocked on Worker 2 immediately via Redis
    w2_status = worker2.status_for("groq", "qwen/qwen3.8-27b")
    assert w2_status["available"] is False
    assert w2_status["status"] == "quota_exhausted"
    assert w2_status["reset_is_authoritative"] is True
    assert w2_status["cooldown_remaining_seconds"] > 7000
    assert model_cooldown_key("groq", "qwen/qwen3.8-27b") in fake_redis.ttls

    # Billing block disables the entire provider across workers
    worker1.record_failure("sambanova", "billing_blocked", model="gpt-oss-120b", cooldown_seconds=3600.0)
    assert worker2.is_available("sambanova", "gpt-oss-120b") is False
    assert worker2.status_for("sambanova")["status"] == "billing_blocked"
    assert provider_billing_key("sambanova") in fake_redis.ttls

    # Simulate TTL expiration -> model recovers automatically
    fake_redis.ttls[model_cooldown_key("groq", "qwen/qwen3.8-27b")] = time.time() - 1.0
    assert worker2.is_available("groq", "qwen/qwen3.8-27b") is True

    # Simulate Redis outage -> degrades visibly to local fallback without crashing
    fake_redis.down = True
    mgr.mark_operation_failure(ConnectionError("down"))
    snap_down = mgr.status_snapshot()
    assert snap_down["status"] == "degraded"
    assert snap_down["mode"] == "local_fallback"
    assert "supersecret" not in json.dumps(snap_down)

    # Reconnect gracefully when Redis comes back
    fake_redis.down = False
    assert mgr.get_client(force_reconnect=True) is fake_redis
    assert mgr.status_snapshot()["status"] == "connected"


# ---- 2. Complete Error Classification Matrix ----
@pytest.mark.parametrize(
    ("status", "body", "headers", "exp_cat", "exp_scope", "exp_auth"),
    [
        (400, "bad parameter value", {}, "invalid_request", "none", False),
        (401, "invalid_api_key gsk_secret12345", {}, "authentication_failed", "auth", False),
        (402, "insufficient credits on account", {}, "billing_blocked", "billing", False),
        (403, "permission denied", {}, "authentication_failed", "auth", False),
        (408, "request timeout", {}, "provider_timeout", "transient", False),
        (413, "payload too large tokens per minute", {"Retry-After": "12"}, "rate_limited", "tpm", True),
        (429, "rate limit exceeded: requests per minute", {"Retry-After": "8"}, "rate_limited", "rpm", True),
        (429, "tokens per minute limit exceeded (TPM)", {"x-ratelimit-reset-tokens": "15s"}, "rate_limited", "tpm", True),
        (
            429,
            "Generate content requests per day limit exceeded retryDelay: '52205s'",
            {},
            "quota_exhausted",
            "daily",
            True,
        ),
        (429, "Monthly quota limit exceeded for project", {}, "quota_exhausted", "monthly", False),
        (500, "internal server error", {}, "provider_unavailable", "transient", False),
        (502, "bad gateway", {}, "provider_unavailable", "transient", False),
        (503, "service unavailable", {}, "provider_unavailable", "transient", False),
        (504, "gateway timeout", {}, "provider_unavailable", "transient", False),
    ],
)
def test_error_classification_matrix(status, body, headers, exp_cat, exp_scope, exp_auth):
    err = classify_http_failure(provider="groq", model="qwen/qwen3.8-27b", http_status=status, body_text=body, headers=headers)
    assert err.category == exp_cat
    assert err.limit_scope == exp_scope
    assert err.reset_is_authoritative is exp_auth
    assert "gsk_secret12345" not in str(err)


def test_gemini_daily_quota_opens_immediately_without_4_failures_or_20s_cooldown():
    reset_provider_health()
    tracker = ProviderHealthTracker()

    class _QuotaClient:
        class models:
            @staticmethod
            def generate_content(**_kw):
                raise RuntimeError(
                    "429 RESOURCE_EXHAUSTED requests per day limit exceeded "
                    "retryDelay: '52205s'"
                )

    prov = GeminiProvider(
        api_key="AQ.AbTestKey123",
        model="gemini-3.8-flash",
        fallback_model="",
        max_retries=5,
        request_interval=0.0,
        client=_QuotaClient(),
        health_tracker=tracker,
        sleep=lambda _s: (_ for _ in ()).throw(AssertionError("Must not sleep on daily quota")),
    )
    t0 = time.perf_counter()
    with pytest.raises(Exception):
        prov.generate("hi")
    assert time.perf_counter() - t0 < 1.0
    st = tracker.status_for("gemini", "gemini-3.8-flash")
    assert st["available"] is False
    assert st["status"] == "quota_exhausted"
    assert st["reset_is_authoritative"] is True
    assert st["cooldown_remaining_seconds"] > 50000


# ---- 3. Immediate Failover Without Sleep & No Duplicate Attempts ----
def test_immediate_failover_without_sleep_across_providers(monkeypatch: pytest.MonkeyPatch):
    _configure_fake_providers(monkeypatch)
    fake_redis = _FakeRedis()
    mgr = RedisClientManager(
        settings=CacheSettings(redis_url="rediss://fake:pw@fake.upstash.io:6379/0"),
        client_factory=lambda _c, _m: fake_redis,
    )
    reg = ProviderRegistry(redis_manager=mgr)
    attempted: list[tuple[str, str]] = []

    def _fake_create_provider(prov_name: str, *, model: str | None = None, **_kw):
        target = model or reg.default_model_for(prov_name)

        class _Stub:
            provider_name = prov_name

            def generate(self, _prompt, **_gkw):
                attempted.append((prov_name, target))
                if prov_name == "groq" and target == "qwen/qwen3.8-27b":
                    err = ClassifiedProviderError(
                        "429 RPM", category="rate_limited", provider="groq", model=target, limit_scope="rpm", retry_after_seconds=30.0
                    )
                    reg.health_tracker.record_failure(prov_name, err.category, model=target, limit_scope="rpm", cooldown_seconds=30.0)
                    raise err
                if prov_name == "sambanova":
                    err = ClassifiedProviderError(
                        "402 billing", category="billing_blocked", provider="sambanova", model=target, limit_scope="billing"
                    )
                    reg.health_tracker.record_failure(prov_name, err.category, model=target, limit_scope="billing")
                    raise err
                return LLMResponse(text='{"ok": true}', model=target, provider=prov_name, usage={"input_tokens": 120, "output_tokens": 30, "total_tokens": 150})

        return _Stub()

    monkeypatch.setattr(reg, "create_provider", _fake_create_provider)
    routed = get_routed_llm_provider(role="paper_analyst", requires_structured_output=True, registry=reg)

    t0 = time.perf_counter()
    resp = routed.generate("verify gap", response_mime_type="application/json")
    elapsed = time.perf_counter() - t0

    assert elapsed < 1.0  # Zero request-path sleep!
    assert resp.text == '{"ok": true}'
    assert len(attempted) == len(set(attempted))  # Zero duplicate attempts
    assert routed.last_call_metrics["fallback_attempts"] >= 1
    assert reg.health_tracker.is_available("groq", "qwen/qwen3.8-27b") is False
    assert reg.health_tracker.is_available("groq", "openai/gpt-oss-120b") is True

    # Also verify execute_with_retry does not sleep by default
    def _always_429():
        raise ClassifiedProviderError("429", category="rate_limited", provider="groq", retryable=True, retry_after_seconds=20.0)

    t1 = time.perf_counter()
    with pytest.raises(ClassifiedProviderError):
        execute_with_retry(_always_429, max_retries=3)
    assert time.perf_counter() - t1 < 0.2


# ---- 4. All Workflows Use Centralized Routing (Never Hardcode Gemini) ----
def test_all_ai_workflows_use_centralized_routed_provider(monkeypatch: pytest.MonkeyPatch):
    _configure_fake_providers(monkeypatch)
    assert isinstance(gap_inv_routes._llm_provider(), _RoutedCls)
    assert isinstance(gap_dev_routes._llm_provider(), _RoutedCls)
    assert isinstance(lifecycle_routes._gap_verification_service().provider, _RoutedCls)
    assert isinstance(lifecycle_routes._hypothesis_service().provider, _RoutedCls)
    assert isinstance(lifecycle_routes._solution_design_service().provider, _RoutedCls)
    assert isinstance(lifecycle_routes._methodology_service().provider, _RoutedCls)
    assert lifecycle_routes._gap_verification_service().provider.role == "gap_researcher"
    assert lifecycle_routes._hypothesis_service().provider.role == "development_planner"
    assert lifecycle_routes._solution_design_service().provider.role == "development_planner"
    assert lifecycle_routes._methodology_service().provider.role == "methodology_agent"


# ---- 5. Diagnostics Endpoint Reports Real States & Never Leaks Secrets ----
def test_provider_diagnostics_states_and_secret_redaction(monkeypatch: pytest.MonkeyPatch):
    _configure_fake_providers(monkeypatch)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_FAST_MODEL", raising=False)
    fake_redis = _FakeRedis()
    fake_redis.down = True
    mgr = RedisClientManager(
        settings=CacheSettings(redis_url="rediss://default:topsecret_redis_pw@fake.upstash.io:6379/0"),
        client_factory=lambda _c, _m: fake_redis,
    )
    reg = ProviderRegistry(redis_manager=mgr)
    reg.health_tracker.record_failure("sambanova", "billing_blocked", model="gpt-oss-120b")
    reg.health_tracker.record_failure("gemini", "quota_exhausted", model="gemini-3.8-flash", limit_scope="daily", cooldown_seconds=3600.0)
    monkeypatch.setattr(orch_routes, "get_provider_registry", lambda: reg)

    current_user = {"id": "u-diag", "email": "d@x.io", "full_name": "Diag", "role": "user", "is_active": True}
    app.dependency_overrides[auth_deps.get_current_user] = lambda: current_user
    try:
        client = TestClient(app)
        res = client.get("/api/v1/agents/providers")
        assert res.status_code == 200
        body = res.json()
        raw = json.dumps(body)
        assert "topsecret_redis_pw" not in raw
        assert "gsk_fake_test_key_001" not in raw
        assert "AQ.AbFakeTestGeminiKey001" not in raw

        assert body["redis_coordination"]["status"] == "degraded"
        by_prov = {p["provider"]: p for p in body["providers"]}
        # Configured without traffic is "configured", NOT falsely "healthy"
        assert by_prov["groq"]["health_status"] == "configured"
        assert by_prov["openrouter"]["health_status"] == "not_configured"
        assert by_prov["openrouter"]["credential_present"] is False
        assert by_prov["sambanova"]["health_status"] == "billing_blocked"
        assert by_prov["sambanova"]["runtime_available"] is False
        assert by_prov["gemini"]["health_status"] == "quota_exhausted"
        assert by_prov["gemini"]["model_available"] is False
    finally:
        app.dependency_overrides.clear()
