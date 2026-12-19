"""Backend tests for fast chat routing, execution levels, lazy context, caching, telemetry, and benchmarks."""

from __future__ import annotations

import asyncio
import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import api.routes.research_workspace as workspace
import api.services.research_agent as agent_service
from api.schemas.research_workspace import ChatRequest
from research_core.config import get_settings
from research_core.providers.llm.base import LLMResponse
from research_core.providers.llm.gemini import GeminiProvider, clear_gemini_client_cache
from research_core.services.chat import (
    ChatIntentRouter,
    ChatRoute,
    ChatRoutingContext,
    DirectChatService,
    LazyContextLoader,
    get_project_context_cache,
    invalidate_project_context_cache,
)
from research_core.services.chat.benchmark import BENCHMARK_PROMPTS, run_benchmark_suite


def _read_sse(response) -> str:
    async def _collect():
        parts = [
            part.decode("utf-8") if isinstance(part, bytes) else part
            async for part in response.body_iterator
        ]
        return "".join(parts)

    return asyncio.run(_collect())


class _FakeChatRepo:
    def __init__(self, *, scope: str = "project", with_project: bool = True) -> None:
        self.scope = scope
        self.with_project = with_project
        self.saved: list[dict] = []
        self.finished: list[dict] = []
        self.recent_calls = 0
        self.paper_calls = 0

    def get_conversation(self, owner, conversation_id):
        return {
            "id": conversation_id,
            "project_id": "internal-proj" if self.with_project else None,
            "scope": self.scope,
            "selected_paper_ids": [],
            "web_search_enabled": False,
        }

    def get_project_by_id(self, owner, project_id):
        return {"id": project_id, "external_id": "ext-proj", "name": "Dysarthric ASR"}

    def get_message_by_client_id(self, *args):
        return None

    def save_message(self, conversation_id, role, content, **kwargs):
        row = {"id": f"{role}-{len(self.saved)+1}", "role": role, "content": content, **kwargs}
        self.saved.append(row)
        return row

    def save_execution(self, *args):
        return "exec-fast-1"

    def get_recent_messages(self, *args, **kwargs):
        self.recent_calls += 1
        return [{"id": "old-1", "role": "user", "content": "previous turn"}]

    def list_paper_records(self, project_id):
        self.paper_calls += 1
        return [{"id": "paper-1", "filename": "study.pdf", "status": "analyzed", "analysis_id": "an-1", "file_path": "/tmp/a.pdf"}]

    def finish_execution(self, *args, **kwargs):
        self.finished.append(kwargs)


def test_intent_router_classifies_all_12_benchmark_prompts_and_ui_overrides():
    router = ChatIntentRouter()
    ctx = ChatRoutingContext(scope="project", has_project=True, paper_count=2, has_active_gap=True)

    for _idx, prompt, expected in BENCHMARK_PROMPTS:
        decision = router.classify_sync(prompt, ctx)
        assert decision.route == expected, f"Prompt '{prompt}' routed to {decision.route}, expected {expected}"

    assert router.classify_sync("Run my training experiment", ctx).route == ChatRoute.EXECUTION

    # Explicit UI actions override ambiguous wording
    assert router.classify_sync("please do it", ChatRoutingContext(scope="project", ui_action="compare_papers")).route == ChatRoute.RESEARCH
    assert router.classify_sync("please do it", ChatRoutingContext(scope="project", ui_action="run_experiment")).route == ChatRoute.EXECUTION

    # Mixed greeting + research task MUST NOT route to INSTANT
    assert router.classify_sync("Hello, please compare my uploaded papers", ctx).route == ChatRoute.RESEARCH


def test_async_router_supports_lightweight_tiebreaker():
    router = ChatIntentRouter()
    long_ambiguous = " ".join(["considering", "potential", "approaches", "across", "multiple", "dimensions", "and", "evaluating", "tradeoffs", "between", "variants", "for", "long", "horizon", "tasks", "in", "practice", "today", "please", "compare"])
    decision = asyncio.run(router.classify(long_ambiguous, llm_classifier=lambda _msg: "RESEARCH"))
    assert decision.route == ChatRoute.RESEARCH
    assert decision.lightweight_classifier_used is True


def test_instant_greeting_skips_langgraph_checkpointer_llm_and_context_loading(monkeypatch):
    repo = _FakeChatRepo(scope="project")
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    monkeypatch.setattr(workspace, "_checkpointer_context", lambda: pytest.fail("Checkpointer must not run for INSTANT greetings"))
    monkeypatch.setattr(agent_service, "build_project_agent", lambda **_kw: pytest.fail("LangGraph project agent must not run for Hello"))
    monkeypatch.setattr(agent_service, "build_general_agent", lambda **_kw: pytest.fail("LangGraph general agent must not run for Hello"))

    resp = workspace.stream_chat("conv-1", ChatRequest(message="Hello!"), "owner-1")
    sse = _read_sse(resp)

    assert "event: message_start" in sse
    assert '"route":"instant"' in sse
    assert "event: message_delta" in sse
    assert "event: message_complete" in sse
    assert repo.recent_calls == 0
    assert repo.paper_calls == 0
    assert repo.finished[0]["status"] == "completed"


def test_direct_llm_streams_without_langgraph_or_research_tools(monkeypatch):
    repo = _FakeChatRepo(scope="project")
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    monkeypatch.setattr(workspace, "_checkpointer_context", lambda: pytest.fail("Checkpointer must not run for DIRECT_LLM"))
    monkeypatch.setattr(agent_service, "build_project_agent", lambda **_kw: pytest.fail("LangGraph must not run for general conceptual questions"))

    class FakeDirectProvider:
        last_call_metrics = {"input_tokens": 12, "output_tokens": 6}

        def generate_stream(self, prompt, **kwargs):
            assert "What is a CNN?" in prompt
            yield "A Convolutional "
            yield "Neural Network (CNN) learns spatial filters."

    monkeypatch.setattr(
        "research_core.services.chat.direct_chat.create_fast_chat_provider",
        lambda: FakeDirectProvider(),
    )

    resp = workspace.stream_chat("conv-2", ChatRequest(message="What is a CNN?"), "owner-1")
    sse = _read_sse(resp)

    assert '"route":"direct_llm"' in sse
    assert "A Convolutional " in sse
    assert "Neural Network (CNN) learns spatial filters." in sse
    assert repo.paper_calls == 0
    assert repo.saved[-1]["content"] == "A Convolutional Neural Network (CNN) learns spatial filters."
    assert repo.saved[-1]["metadata"]["route"] == "direct_llm"


def test_direct_chat_cancellation_and_history_truncation():
    class FakeCancel:
        def __init__(self):
            self.flag = False

        def is_set(self):
            return self.flag

    cancel = FakeCancel()

    class ChunkProvider:
        last_call_metrics = {}

        def generate_stream(self, _prompt):
            yield "First token "
            cancel.flag = True
            yield "Second token should not appear"

    service = DirectChatService(provider_factory=lambda: ChunkProvider())
    huge_history = [{"role": "user", "content": "x" * 9000} for _ in range(5)]
    events = list(service.stream("Hi?", history=huge_history, cancel_event=cancel))
    deltas = [e["data"]["content"] for e in events if e["event"] == "message_delta"]
    assert deltas == ["First token "]
    assert events[-1]["data"]["status"] == "cancelled"


def test_execution_route_dispatches_via_execution_manager(monkeypatch):
    repo = _FakeChatRepo(scope="project")
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    monkeypatch.setattr(workspace, "_checkpointer_context", lambda: pytest.fail("LangGraph checkpointer not needed for EXECUTION route"))

    submitted = []

    class FakeManager:
        def submit_job(self, *, owner_id, code_project_id, request):
            submitted.append((owner_id, code_project_id, request.entry_point))
            return {"id": "job-999", "status": "queued"}

    monkeypatch.setattr(
        "research_core.services.chat.execution_dispatcher.ChatExecutionDispatcher._job_manager",
        lambda self: FakeManager(),
    )
    monkeypatch.setattr(
        "research_core.services.chat.execution_dispatcher.ChatExecutionDispatcher._environment_id",
        lambda self, owner_id, project_id, explicit_env_id=None: "env-42",
    )

    resp = workspace.stream_chat(
        "conv-exec",
        ChatRequest(
            message="Run my training experiment",
            ui_action="run_experiment",
            selected_code_project_id="cp-123",
        ),
        "owner-1",
    )
    sse = _read_sse(resp)

    assert submitted == [("owner-1", "cp-123", "src/training/trainer.py")]
    assert "job-999" in sse
    assert '"route":"execution"' in sse


def test_lazy_context_cache_hits_and_invalidates():
    cache = get_project_context_cache()
    cache.clear()
    repo = _FakeChatRepo(scope="project")
    conv = {"id": "c1", "project_id": "proj-cache", "scope": "project", "selected_paper_ids": []}
    proj = {"id": "proj-cache", "external_id": "ext", "name": "Cache Proj"}
    loader = LazyContextLoader(cache=cache)

    first = loader.load_for_route(ChatRoute.RESEARCH, repo=repo, owner_id="u1", conversation_id="c1", conversation=conv, project=proj)
    second = loader.load_for_route(ChatRoute.RESEARCH, repo=repo, owner_id="u1", conversation_id="c1", conversation=conv, project=proj)

    assert repo.paper_calls == 1
    assert first["context"]["cached_papers_summary"] == second["context"]["cached_papers_summary"]

    invalidate_project_context_cache("proj-cache")
    loader.load_for_route(ChatRoute.RESEARCH, repo=repo, owner_id="u1", conversation_id="c1", conversation=conv, project=proj)
    assert repo.paper_calls == 2


def test_gemini_client_pooling_and_model_strategy_settings(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-pool")
    monkeypatch.setenv("FAST_CHAT_MODEL", "gemini-fast-test")
    monkeypatch.setenv("RESEARCH_MODEL", "gemini-research-test")
    monkeypatch.setenv("REASONING_MODEL", "gemini-reasoning-test")
    monkeypatch.setenv("FAST_CHAT_MIN_REQUEST_INTERVAL", "0")
    settings = get_settings(reload=True)

    assert settings.llm.effective_fast_chat_model == "gemini-fast-test"
    assert settings.llm.effective_research_model == "gemini-research-test"
    assert settings.llm.effective_reasoning_model == "gemini-reasoning-test"
    assert settings.llm.fast_chat_min_request_interval == 0.0

    clear_gemini_client_cache()
    created = []
    import google.genai as real_genai

    class DummyClient:
        pass

    monkeypatch.setattr(real_genai, "Client", lambda **kwargs: created.append(kwargs) or DummyClient())
    p1 = GeminiProvider(api_key="test-key-pool", request_interval=0)
    p2 = GeminiProvider(api_key="test-key-pool", request_interval=0)
    assert p1.client is p2.client
    assert len(created) == 1
    clear_gemini_client_cache()
    get_settings(reload=True)


def test_research_agent_selective_tool_filtering_shrinks_prompt_scope():
    from api.services.research_agent import _select_tools_for_intent
    from research_core.agents.registry import ResearchTool

    sample_tools = [
        ResearchTool("get_project_context", "ctx", lambda: {}),
        ResearchTool("compare_research_papers", "compare", lambda: {}),
        ResearchTool("generate_manuscript_section", "ms", lambda: {}),
        ResearchTool("propose_model_architectures", "arch", lambda: {}),
    ]
    focused = _select_tools_for_intent(sample_tools, "Compare the uploaded papers")
    names = {t.name for t in focused}
    assert "compare_research_papers" in names
    assert "get_project_context" in names
    assert "generate_manuscript_section" not in names

    all_tools = _select_tools_for_intent(sample_tools, None)
    assert len(all_tools) == len(sample_tools)


def test_ownership_and_404_preserved_before_routing(monkeypatch):
    class DeniedRepo(_FakeChatRepo):
        def get_conversation(self, owner, conv_id):
            return None

    monkeypatch.setattr(workspace, "_repository", lambda: DeniedRepo())
    with pytest.raises(HTTPException) as exc:
        workspace.stream_chat("foreign-conv", ChatRequest(message="Hello"), "intruder")
    assert exc.value.status_code == 404


def test_direct_llm_propagates_provider_error_as_safe_sse_event(monkeypatch):
    from research_core.exceptions import ProviderGenerationError

    repo = _FakeChatRepo(scope="general", with_project=False)
    monkeypatch.setattr(workspace, "_repository", lambda: repo)

    class FailingProvider:
        def generate_stream(self, _prompt, **kwargs):
            raise ProviderGenerationError(
                "DNS lookup failed",
                diagnostics={
                    "provider_error_classification": "network_or_dns_failure",
                    "retryable": True,
                    "correlation_id": "corr-fast-1",
                    "failure_message": "SECRET_SHOULD_NOT_LEAK",
                },
            )

    monkeypatch.setattr(
        "research_core.services.chat.direct_chat.create_fast_chat_provider",
        lambda: FailingProvider(),
    )
    resp = workspace.stream_chat("conv-err", ChatRequest(message="Explain CNN in simple words."), "owner-1")
    sse = _read_sse(resp)
    assert "event: error" in sse
    assert "network_or_dns_failure" in sse
    assert "SECRET_SHOULD_NOT_LEAK" not in sse
    assert repo.finished[-1]["status"] == "failed"


def test_reproducible_benchmark_suite_measures_latency_and_reduction():
    report = run_benchmark_suite()
    assert report["prompt_count"] == 12
    assert report["optimized"]["total_llm_calls"] < report["baseline"]["total_llm_calls"]
    assert report["optimized"]["total_db_queries"] < report["baseline"]["total_db_queries"]
    assert report["optimized"]["instant_latency_ms"]["median"] < report["baseline"]["latency_ms"]["median"]
    assert report["optimized"]["direct_llm_latency_ms"]["median"] < report["baseline"]["latency_ms"]["median"]


def test_batched_chat_turn_persistence_and_index_migration(monkeypatch):
    from pathlib import Path
    import subprocess
    import sys
    import adapters.persistence.postgres_chat as pg_chat_mod
    from database.session import pool_status

    backend_dir = Path(__file__).resolve().parents[1]
    heads = subprocess.run([sys.executable, "-m", "alembic", "heads"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
    assert len([ln for ln in heads.stdout.splitlines() if "(head)" in ln]) == 1
    sql = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head", "--sql"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
    assert "ix_research_conversations_owner_archived_updated" in sql.stdout

    stats = pool_status()
    assert set(stats.keys()) >= {"pool_size", "checked_in", "checked_out", "overflow"}

    # Verify stream_chat uses single-roundtrip prepare_chat_turn & complete_chat_turn when present
    calls = {"prepare": 0, "complete": 0, "legacy_save": 0}

    class BatchedRepo:
        def prepare_chat_turn(self, owner_id, conv_id, *, message, client_message_id=None, history_limit=12, fetch_history=True, web_search_configured=True):
            calls["prepare"] += 1
            return {
                "found": True,
                "conflict": False,
                "conversation": {"id": conv_id, "project_id": None, "scope": "general", "selected_paper_ids": [], "web_search_enabled": False},
                "project": None,
                "user_message": {"id": "u-1", "role": "user", "content": message},
                "execution_id": "exec-batch-1",
                "history": [],
                "db_query_count": 3,
            }

        def complete_chat_turn(self, conv_id, exec_id, *, content, status="completed", metadata=None, error_code=None, selected_tools=None):
            calls["complete"] += 1
            return {"assistant_message": {"id": "a-1", "role": "assistant", "content": content}, "db_query_count": 2}

        def save_message(self, *args, **kwargs):
            calls["legacy_save"] += 1
            raise AssertionError("Should use batched complete_chat_turn instead of legacy save_message")

    monkeypatch.setattr(workspace, "_repository", lambda: BatchedRepo())
    resp = workspace.stream_chat("conv-batched", ChatRequest(message="Thanks!"), "owner-1")
    sse = _read_sse(resp)
    assert "event: message_complete" in sse
    assert calls == {"prepare": 1, "complete": 1, "legacy_save": 0}


def test_context_cache_prevents_cross_user_and_cross_project_leakage_and_expires():
    from research_core.services.chat import ProjectContextCache

    cache = ProjectContextCache(ttl_seconds=1.0, max_entries=16)
    cache.set("owner-A", "proj-1", "project", [], [{"paper_id": "pA", "filename": "a.pdf"}])
    cache.set_active_gap("owner-A", "proj-1", "conv-1", "gap-1", {"id": "gap-1", "title": "Secret Gap A"}, "v1")

    # No cross-user or cross-project leakage
    assert cache.get("owner-B", "proj-1", "project", []) is None
    assert cache.get("owner-A", "proj-2", "project", []) is None
    assert cache.get_active_gap("owner-B", "proj-1", "conv-1", "gap-1", "v1") is None
    assert cache.get_active_gap("owner-A", "proj-2", "conv-1", "gap-1", "v1") is None

    # Cache hit for authorized owner+project
    assert cache.get("owner-A", "proj-1", "project", [])[0]["paper_id"] == "pA"
    assert cache.get_active_gap("owner-A", "proj-1", "conv-1", "gap-1", "v1")["title"] == "Secret Gap A"

    # Project invalidation bumps version and evicts both papers and gap cache
    prev_ver = cache.project_version("proj-1")
    cache.invalidate_project("proj-1")
    assert cache.project_version("proj-1") == prev_ver + 1
    assert cache.get("owner-A", "proj-1", "project", []) is None
    assert cache.get_active_gap("owner-A", "proj-1", "conv-1", "gap-1", "v1") is None


def test_separated_rate_limiting_research_does_not_block_fast_chat():
    import threading
    import time as py_time
    from research_core.providers.llm.gemini import reset_provider_rate_limiters

    reset_provider_rate_limiters()

    class SlowModels:
        def generate_content(self, **_kw):
            py_time.sleep(0.12)
            return SimpleNamespace(text="research ok", usage_metadata=None)

    class FastModels:
        def generate_content(self, **_kw):
            return SimpleNamespace(text="fast ok", usage_metadata=None)

    research_provider = GeminiProvider(
        client=SimpleNamespace(models=SlowModels()),
        request_interval=0.05,
        lane="research",
        max_concurrency=1,
    )
    fast_provider = GeminiProvider(
        client=SimpleNamespace(models=FastModels()),
        request_interval=0.0,
        lane="fast_chat",
        max_concurrency=8,
        sleep=lambda _s: pytest.fail("fast_chat must never sleep on research interval"),
    )

    research_done = threading.Event()
    t = threading.Thread(target=lambda: (research_provider.generate("research query"), research_done.set()))
    t.start()
    py_time.sleep(0.02)

    t0 = py_time.perf_counter()
    res = fast_provider.generate("fast question")
    elapsed_ms = (py_time.perf_counter() - t0) * 1000.0
    t.join(timeout=2.0)

    assert res.text == "fast ok"
    assert elapsed_ms < 60.0
    assert research_done.is_set()
    reset_provider_rate_limiters()


def test_concurrency_benchmark_scales_up_to_25_users():
    from research_core.services.chat.benchmark import run_concurrency_benchmark

    report = run_concurrency_benchmark(concurrency_levels=(1, 5, 10, 25))
    levels = {row["concurrent_users"]: row for row in report["levels"]}
    assert set(levels.keys()) == {1, 5, 10, 25}
    for users in (1, 5, 10, 25):
        assert levels[users]["completed"] == users
        assert levels[users]["error_rate"] == 0.0
        assert levels[users]["gemini_quota_errors"] == 0


def test_circuit_breaker_health_tracking_and_fallback_recovery():
    from research_core.exceptions import ProviderGenerationError
    from research_core.providers.llm.gemini import (
        get_provider_health_snapshot,
        reset_provider_health,
    )

    reset_provider_health()

    class OutageError(Exception):
        status_code = 503

    class FlakyModels:
        def __init__(self):
            self.calls = []

        def generate_content(self, **kwargs):
            model = kwargs["model"]
            self.calls.append(model)
            if model == "primary-cb":
                raise OutageError("503 UNAVAILABLE")
            return SimpleNamespace(text="recovered via fallback", usage_metadata=None)

    client = SimpleNamespace(models=FlakyModels())
    provider = GeminiProvider(
        client=client,
        model="primary-cb",
        fallback_model="fallback-cb",
        max_retries=1,
        request_interval=0,
        cb_failure_threshold=2,
        cb_cooldown_seconds=30.0,
        sleep=lambda _: None,
    )

    # First two calls try primary -> 503 -> succeed on fallback; 2nd failure opens primary circuit.
    assert provider.generate("q1").text == "recovered via fallback"
    assert provider.generate("q2").text == "recovered via fallback"
    # Third call must skip primary completely while circuit is open!
    before_calls = len(client.models.calls)
    assert provider.generate("q3").text == "recovered via fallback"
    assert client.models.calls[before_calls:] == ["fallback-cb"]

    snapshot = get_provider_health_snapshot()
    assert snapshot[f"primary-cb#{id(client)}"]["state"] == "open"
    assert snapshot[f"fallback-cb#{id(client)}"]["state"] == "closed"

    # Non-retryable unsupported_model (404) never retries
    class NotFoundError(Exception):
        status_code = 404

    class UnsupportedModels:
        def __init__(self):
            self.calls = 0

        def generate_content(self, **_kwargs):
            self.calls += 1
            raise NotFoundError("404 model not found")

    bad_client = SimpleNamespace(models=UnsupportedModels())
    bad_provider = GeminiProvider(
        client=bad_client,
        model="nonexistent-model",
        fallback_model="fallback-cb",
        max_retries=3,
        request_interval=0,
        sleep=lambda _: None,
    )
    with pytest.raises(ProviderGenerationError) as caught:
        bad_provider.generate("hi")
    assert caught.value.diagnostics["provider_error_classification"] == "unsupported_model"
    assert bad_client.models.calls == 1
    reset_provider_health()


def test_fallback_capability_verification_blocks_incompatible_research_fallback():
    from research_core.providers.llm.gemini import (
        ModelCapabilities,
        register_model_capabilities,
        verify_fallback_compatibility,
    )

    register_model_capabilities(
        "tiny-text-only-fallback",
        ModelCapabilities(streaming=True, structured_output=False, tool_calling=False, context_window=32000, verified=True),
    )

    ok_chat, _ = verify_fallback_compatibility("tiny-text-only-fallback", require_streaming=True)
    ok_research, reason = verify_fallback_compatibility(
        "tiny-text-only-fallback",
        require_structured_output=True,
        require_tool_calling=True,
    )
    assert ok_chat is True
    assert ok_research is False
    assert "structured output" in reason

    class _OnlyPrimaryClient:
        class models:
            calls = []

            @classmethod
            def generate_content(cls, **kwargs):
                cls.calls.append(kwargs["model"])
                raise ConnectionResetError("connection reset")

    provider = GeminiProvider(
        client=_OnlyPrimaryClient(),
        model="gemini-3.8-flash",
        fallback_model="tiny-text-only-fallback",
        max_retries=1,
        request_interval=0,
        requires_tool_calling=True,
        sleep=lambda _: None,
    )
    with pytest.raises(Exception):
        provider.generate("test", response_mime_type="application/json", response_schema={"type": "object"})
    # Must NOT have fallen back to the tool-incompatible model!
    assert _OnlyPrimaryClient.models.calls == ["gemini-3.8-flash"]


def test_graph_agent_node_recovers_single_node_transient_error_without_rerunning_tools():
    from research_core.agents.graph import create_research_agent
    from research_core.agents.registry import ResearchTool, ResearchToolRegistry
    from research_core.agents.runtime import ResearchAgentRuntime
    from research_core.exceptions import ProviderGenerationError

    tool_calls = 0

    def sample_tool(query: str):
        nonlocal tool_calls
        tool_calls += 1
        return {"hits": [f"result for {query}"]}

    class NodeTransientProvider:
        def __init__(self):
            self.gen_calls = 0

        def generate(self, prompt, **kwargs):
            self.gen_calls += 1
            if self.gen_calls == 1:
                return LLMResponse(
                    '{"action":"tool","tool_name":"sample_tool","arguments_json":"{\\"query\\":\\"asr\\"}","response":"","user_status":"Searching"}',
                    "m",
                    "mock",
                )
            if self.gen_calls == 2:
                raise ProviderGenerationError(
                    "Transient 503",
                    diagnostics={"provider_error_classification": "transient_server_error", "retryable": True},
                )
            return LLMResponse(
                '{"action":"final","tool_name":"","arguments_json":"{}","response":"Recovered answer cleanly.","user_status":"Done"}',
                "m",
                "mock",
            )

    registry = ResearchToolRegistry(
        [ResearchTool("sample_tool", "sample", sample_tool, parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]})]
    )
    provider = NodeTransientProvider()
    graph = create_research_agent(provider, registry, max_iterations=4)
    events = list(ResearchAgentRuntime(graph).stream("run tool", context={}, thread_id="node-retry-1"))
    complete = [e for e in events if e["event"] == "message_complete"][-1]
    assert complete["data"]["content"] == "Recovered answer cleanly."
    # Tool executed ONLY once even though agent_node recovered from transient error on iteration 2
    assert tool_calls == 1
    assert provider.gen_calls == 3


def test_model_fallback_settings_and_isolated_dev_auth_bypass_guard(monkeypatch):
    from auth.dependencies import is_dev_auth_bypass_enabled

    monkeypatch.setenv("FAST_CHAT_MODEL", "fast-m")
    monkeypatch.setenv("FAST_CHAT_FALLBACK_MODEL", "fast-fb")
    monkeypatch.setenv("RESEARCH_MODEL", "res-m")
    monkeypatch.setenv("RESEARCH_FALLBACK_MODEL", "res-fb")
    monkeypatch.setenv("REASONING_MODEL", "rsn-m")
    monkeypatch.setenv("REASONING_FALLBACK_MODEL", "rsn-fb")
    s = get_settings(reload=True)
    assert s.llm.effective_fast_chat_model == "fast-m"
    assert s.llm.effective_fast_chat_fallback_model == "fast-fb"
    assert s.llm.effective_research_model == "res-m"
    assert s.llm.effective_research_fallback_model == "res-fb"
    assert s.llm.effective_reasoning_model == "rsn-m"
    assert s.llm.effective_reasoning_fallback_model == "rsn-fb"

    # Auth bypass disabled by default when flags are unset
    monkeypatch.delenv("TOPICDOC_DEV_AUTH_BYPASS", raising=False)
    monkeypatch.delenv("DEV_AUTH_BYPASS", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    assert is_dev_auth_bypass_enabled() is False

    # Allowed strictly in explicit development env (via TOPICDOC_DEV_AUTH_BYPASS or DEV_AUTH_BYPASS)
    monkeypatch.setenv("TOPICDOC_DEV_AUTH_BYPASS", "1")
    monkeypatch.setenv("APP_ENV", "development")
    assert is_dev_auth_bypass_enabled() is True
    monkeypatch.delenv("TOPICDOC_DEV_AUTH_BYPASS", raising=False)
    monkeypatch.setenv("DEV_AUTH_BYPASS", "true")
    assert is_dev_auth_bypass_enabled() is True

    # Forbidden in production mode
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError, match="production"):
        is_dev_auth_bypass_enabled()

    monkeypatch.delenv("TOPICDOC_DEV_AUTH_BYPASS", raising=False)
    monkeypatch.delenv("DEV_AUTH_BYPASS", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    get_settings(reload=True)

