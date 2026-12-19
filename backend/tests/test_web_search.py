"""Tests for functional web search tool registration, scope isolation, SSE, and persistence."""

import asyncio
import json
import threading
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
import requests
from fastapi import HTTPException

import api.routes.research_workspace as workspace
import api.services.research_agent as agent_service
from api.schemas.research_workspace import ChatRequest, ConversationCreateRequest, ConversationUpdateRequest
from research_core.agents.graph import AgentDecision, build_agent_decision_schema, create_research_agent
from research_core.agents.registry import ResearchTool, ResearchToolRegistry
from research_core.agents.runtime import ResearchAgentRuntime
from research_core.exceptions import AnalysisNotFoundError
from research_core.providers.llm.base import LLMResponse
from research_core.providers.llm.gemini import _to_gemini_schema
from research_core.services.web_search import WebSearchError, WebSearchService, resolve_web_search_provider


class FakeProvider:
    model = "fake-gemini"

    def __init__(self, decisions, stream_chunks=None):
        self.decisions = list(decisions)
        self.stream_chunks = list(stream_chunks or [])
        self.prompts = []

    def generate(self, prompt, **kwargs):
        self.prompts.append(prompt)
        decision = self.decisions.pop(0)
        return LLMResponse(json.dumps(decision), "fake-gemini", "mock")

    def generate_stream(self, prompt, **kwargs):
        self.prompts.append(prompt)
        for chunk in self.stream_chunks:
            yield chunk


def _read_sse(response):
    async def _consume():
        parts = [
            part.decode() if isinstance(part, bytes) else part
            async for part in response.body_iterator
        ]
        return "".join(parts)
    return asyncio.run(_consume())


def test_web_search_disabled_prevents_tool_registration_and_invocation(monkeypatch):
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "true")
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret")

    # General agent without web search has no tools at all
    captured = {}

    def fake_create_agent(provider, registry, **kwargs):
        captured["general_tools"] = [t["name"] for t in registry.descriptions()]
        return SimpleNamespace(stream=lambda *a, **kw: iter([]))

    import research_core.agents.graph as graph_mod
    monkeypatch.setattr(graph_mod, "create_research_agent", fake_create_agent)
    agent_service.build_general_agent(web_search_enabled=False)
    assert captured["general_tools"] == []

    # Project agent without web search excludes web_search
    class FakeChatRepo:
        def list_paper_records(self, project_id):
            return [{"id": "p1", "filename": "paper1.pdf", "status": "uploaded", "analysis_id": None, "file_path": "/tmp/p1.pdf"}]

    monkeypatch.setattr(agent_service, "PostgresResearchChatRepository", FakeChatRepo)
    monkeypatch.setattr(agent_service, "_services", lambda: (None, SimpleNamespace(provider=object()), None, None, None))
    monkeypatch.setattr(
        graph_mod,
        "create_research_agent",
        lambda provider, registry, **kwargs: captured.update({"project_tools": [t["name"] for t in registry.descriptions()]}) or SimpleNamespace(stream=lambda *a, **kw: iter([])),
    )
    agent_service.build_project_agent(
        owner_id="owner-1",
        project={"id": "proj-1", "external_id": "ext-1", "name": "Proj"},
        scope="project",
        selected_paper_ids=[],
        web_search_enabled=False,
    )
    assert "web_search" not in captured["project_tools"]


def test_stream_chat_uses_persisted_web_search_setting_not_client_flag(monkeypatch):
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "true")
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-secret")

    class Repo:
        def get_conversation(self, owner, conv_id):
            return {"id": conv_id, "project_id": None, "scope": "general", "selected_paper_ids": [], "web_search_enabled": False}
        def get_message_by_client_id(self, *args): return None
        def save_message(self, conv_id, role, content, **kwargs): return {"id": f"{role}-1", "role": role, "content": content}
        def save_execution(self, *args): return "exec-1"
        def get_recent_messages(self, *args, **kwargs): return []
        def finish_execution(self, *args, **kwargs): pass

    seen = {}
    monkeypatch.setattr(workspace, "_repository", Repo)
    monkeypatch.setattr(workspace, "_checkpointer_context", lambda: nullcontext(SimpleNamespace(setup=lambda: None)))
    monkeypatch.setattr(workspace, "_CHECKPOINTER_READY", True)

    class Runtime:
        def stream(self, *args, **kwargs):
            yield {"event": "message_delta", "data": {"content": "Answer"}}
            yield {"event": "message_complete", "data": {"content": "Answer", "status": "completed"}}

    def fake_general(**kwargs):
        seen["web_search_enabled"] = kwargs.get("web_search_enabled")
        return Runtime()

    monkeypatch.setattr(agent_service, "build_general_agent", fake_general)
    # Client tries to pass web_search_enabled=True, but persisted conversation is False.
    response = workspace.stream_chat("conv-1", ChatRequest(message="Search arxiv for transformers", web_search_enabled=True), "owner-1")
    _read_sse(response)
    assert seen["web_search_enabled"] is False


def test_web_search_enabled_registers_tool_in_general_project_and_selected_scopes(monkeypatch):
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "true")
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret")

    import research_core.agents.graph as graph_mod
    recorded = {}

    def capture_graph(provider, registry, **kwargs):
        recorded["tools"] = [t["name"] for t in registry.descriptions()]
        recorded["max_iterations"] = kwargs.get("max_iterations")
        return SimpleNamespace(stream=lambda *a, **kw: iter([]))

    monkeypatch.setattr(graph_mod, "create_research_agent", capture_graph)
    agent_service.build_general_agent(web_search_enabled=True)
    assert recorded["tools"] == ["web_search"]
    assert recorded["max_iterations"] >= 3

    class FakeChatRepo:
        def list_paper_records(self, project_id):
            return [
                {"id": "p1", "filename": "a.pdf", "status": "uploaded", "analysis_id": None, "file_path": "/tmp/a.pdf"},
                {"id": "p2", "filename": "b.pdf", "status": "uploaded", "analysis_id": None, "file_path": "/tmp/b.pdf"},
            ]

    monkeypatch.setattr(agent_service, "PostgresResearchChatRepository", FakeChatRepo)
    monkeypatch.setattr(agent_service, "_services", lambda: (None, SimpleNamespace(provider=object()), None, None, None))

    captured_registries = {}
    monkeypatch.setattr(
        graph_mod,
        "create_research_agent",
        lambda provider, registry, **kwargs: captured_registries.setdefault("selected", registry) or SimpleNamespace(stream=lambda *a, **kw: iter([])),
    )
    _rt, _repo, ctx = agent_service.build_project_agent(
        owner_id="owner-1",
        project={"id": "proj-1", "external_id": "ext-1", "name": "Proj"},
        scope="selected",
        selected_paper_ids=["p1"],
        web_search_enabled=True,
    )
    assert [p["paper_id"] for p in ctx["papers"]] == ["p1"]
    assert captured_registries["selected"].get("web_search") is not None
    # Selected-paper authorization remains enforced: unselected p2 cannot be accessed.
    with pytest.raises(AnalysisNotFoundError):
        captured_registries["selected"].get("analyze_paper").handler("p2")


def test_conversation_owner_validation_enforced_for_patch_and_stream(monkeypatch):
    class Repo:
        def update_conversation(self, owner, conv_id, **changes):
            return None if owner != "owner-1" else {"id": conv_id, "title": "t", "web_search_enabled": True}
        def get_conversation(self, owner, conv_id):
            return None

    monkeypatch.setenv("WEB_SEARCH_ENABLED", "true")
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-secret")
    monkeypatch.setattr(workspace, "_repository", Repo)

    with pytest.raises(HTTPException) as patch_denied:
        workspace.patch_conversation("conv-1", ConversationUpdateRequest(web_search_enabled=True), "other-owner")
    assert patch_denied.value.status_code == 404

    with pytest.raises(HTTPException) as chat_denied:
        workspace.stream_chat("conv-1", ChatRequest(message="hi"), "other-owner")
    assert chat_denied.value.status_code == 404


def test_web_search_service_providers_and_failure_handling(monkeypatch):
    # Blank query rejected
    service = WebSearchService(provider="tavily")
    with pytest.raises(WebSearchError):
        service.search("   ")

    # Tavily success normalizes title, url, domain, snippet
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-key")
    class FakeSession:
        def __init__(self, payload=None, exc=None):
            self.payload = payload
            self.exc = exc
        def post(self, *args, **kwargs):
            if self.exc:
                raise self.exc
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: self.payload)

    tavily_service = WebSearchService(
        provider="tavily",
        session=FakeSession(payload={
            "results": [
                {"title": "Attention Is All You Need", "url": "https://arxiv.org/abs/1706.03762", "content": "Transformer architecture paper."},
                {"title": "Invalid", "url": "javascript:alert(1)", "content": "bad"},
            ]
        }),
    )
    res = tavily_service.search("transformer paper")
    assert res["result_count"] == 1
    assert res["results"][0]["domain"] == "arxiv.org"
    assert res["results"][0]["index"] == 1

    # Timeout handled cleanly
    timeout_service = WebSearchService(provider="tavily", session=FakeSession(exc=requests.Timeout("timed out")))
    with pytest.raises(WebSearchError, match="timed out"):
        timeout_service.search("transformer paper")

    # Serper provider works
    monkeypatch.setenv("SERPER_API_KEY", "serper-key")
    serper_service = WebSearchService(
        provider="serper",
        session=FakeSession(payload={"organic": [{"title": "PyTorch Docs", "link": "https://pytorch.org/docs/", "snippet": "Official docs."}]}),
    )
    serper_res = serper_service.search("pytorch docs")
    assert serper_res["results"][0]["domain"] == "pytorch.org"

    # Gemini grounding provider extracts chunks and supports
    fake_chunk = SimpleNamespace(web=SimpleNamespace(uri="https://nature.com/articles/123", title="Nature Study", domain="nature.com"))
    fake_support = SimpleNamespace(segment=SimpleNamespace(text="Key finding from study."), grounding_chunk_indices=[0])
    fake_response = SimpleNamespace(
        text="Summary",
        candidates=[SimpleNamespace(grounding_metadata=SimpleNamespace(grounding_chunks=[fake_chunk], grounding_supports=[fake_support]))],
    )
    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kw: fake_response))
    gemini_service = WebSearchService(provider="gemini", genai_client=fake_client)
    gem_res = gemini_service.search("latest study")
    assert gem_res["results"][0]["title"] == "Nature Study"
    assert gem_res["results"][0]["snippet"] == "Key finding from study."

    # Provider auto-selection respects WEB_SEARCH_ENABLED
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "false")
    assert resolve_web_search_provider() is None


def test_agent_emits_web_search_sse_progress_sources_and_handles_tool_errors(monkeypatch):
    provider = FakeProvider(
        decisions=[
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "attention mechanism"}, "user_status": "Searching"},
            {"action": "final", "response": ""},
        ],
        stream_chunks=["Transformers rely on self-attention [1].\n\nSources:\n[1] Attention Paper — arxiv.org (https://arxiv.org/abs/1706.03762)"],
    )
    web_tool = ResearchTool(
        "web_search",
        "Search external web",
        lambda query: {
            "query": query,
            "provider": "tavily",
            "result_count": 1,
            "results": [{"index": 1, "title": "Attention Paper", "url": "https://arxiv.org/abs/1706.03762", "domain": "arxiv.org", "snippet": "Self-attention paper."}],
        },
    )
    graph = create_research_agent(provider, ResearchToolRegistry([web_tool]), max_iterations=4)
    events = list(ResearchAgentRuntime(graph).stream("Explain attention", context={}, thread_id="t-web"))

    statuses = [e["data"]["status"] for e in events if e["event"] == "agent_status"]
    assert "Searching the web..." in statuses
    assert "Found 1 source." in statuses
    assert "Reading sources..." in statuses
    assert "Synthesizing findings..." in statuses
    tool_results = [e for e in events if e["event"] == "tool_result"]
    assert tool_results[0]["data"]["status"] == "completed"
    assert tool_results[0]["data"]["sources"][0]["url"] == "https://arxiv.org/abs/1706.03762"
    complete = [e for e in events if e["event"] == "message_complete"][-1]
    assert complete["data"]["sources"][0]["domain"] == "arxiv.org"

    # Search provider failure emits tool_result status="failed"
    fail_provider = FakeProvider(
        decisions=[
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "test"}},
            {"action": "final", "response": ""},
        ],
        stream_chunks=["Web search failed, so I cannot cite live sources."],
    )
    def failing_search(query):
        raise WebSearchError("External web search failed.")
    fail_graph = create_research_agent(fail_provider, ResearchToolRegistry([ResearchTool("web_search", "Search", failing_search)]), max_iterations=4)
    fail_events = list(ResearchAgentRuntime(fail_graph).stream("test", context={}, thread_id="t-fail"))
    fail_tool_results = [e for e in fail_events if e["event"] == "tool_result"]
    assert fail_tool_results[0]["data"]["status"] == "failed"
    assert "failed" in fail_tool_results[0]["data"]["error"].lower()


def test_web_search_cancellation_stops_execution():
    cancel = threading.Event()
    cancel.set()
    service = WebSearchService(provider="tavily")
    with pytest.raises(WebSearchError, match="cancelled"):
        service.search("anything", cancel_event=cancel)

    provider = FakeProvider(decisions=[{"action": "final", "response": "should not run"}])
    graph = create_research_agent(provider, ResearchToolRegistry([]), max_iterations=2)
    events = list(ResearchAgentRuntime(graph).stream("hi", context={}, thread_id="t-cancel", cancel_event=cancel))
    assert provider.prompts == []
    complete = [e for e in events if e["event"] == "message_complete"][-1]
    assert complete["data"]["status"] == "cancelled"


def test_stream_chat_persists_web_sources_in_assistant_metadata(monkeypatch):
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "true")
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-secret")

    saved_messages = []

    class Repo:
        def get_conversation(self, owner, conv_id):
            return {"id": conv_id, "project_id": None, "scope": "general", "selected_paper_ids": [], "web_search_enabled": True}
        def get_message_by_client_id(self, *args): return None
        def save_message(self, conv_id, role, content, **kwargs):
            row = {"id": f"{role}-1", "role": role, "content": content, "metadata": kwargs.get("metadata") or {}}
            saved_messages.append(row)
            return row
        def save_execution(self, *args): return "exec-1"
        def get_recent_messages(self, *args, **kwargs): return []
        def finish_execution(self, *args, **kwargs): pass

    monkeypatch.setattr(workspace, "_repository", Repo)
    monkeypatch.setattr(workspace, "_checkpointer_context", lambda: nullcontext(SimpleNamespace(setup=lambda: None)))
    monkeypatch.setattr(workspace, "_CHECKPOINTER_READY", True)

    sources = [{"index": 1, "title": "ArXiv", "url": "https://arxiv.org/abs/1706.03762", "domain": "arxiv.org", "snippet": "Paper"}]

    class Runtime:
        def stream(self, *args, **kwargs):
            yield {"event": "agent_status", "data": {"status": "Searching the web..."}}
            yield {"event": "tool_start", "data": {"tool": "web_search", "status": "running"}}
            yield {"event": "tool_result", "data": {"tool": "web_search", "status": "completed", "result_count": 1, "sources": sources}}
            yield {"event": "message_delta", "data": {"content": "Found source [1]."}}
            yield {"event": "message_complete", "data": {"content": "Found source [1].", "status": "completed", "sources": sources}}

    monkeypatch.setattr(agent_service, "build_general_agent", lambda **kwargs: Runtime())
    response = workspace.stream_chat("conv-1", ChatRequest(message="Search arxiv", web_search_enabled=True), "owner-1")
    body = _read_sse(response)
    assert "Searching the web..." in body
    assert "https://arxiv.org/abs/1706.03762" in body
    assert saved_messages[1]["metadata"]["sources"] == sources


def test_tool_schema_and_agent_decision_preserve_web_search_query():
    tool = agent_service._build_web_search_tool()
    schema = tool.parameter_schema()
    assert schema["properties"]["query"]["type"] == "string"
    assert schema["required"] == ["query"]

    registry = ResearchToolRegistry([tool])
    desc = registry.descriptions()[0]
    assert desc["parameters"]["required"] == ["query"]
    assert "query" in desc["parameters"]["properties"]

    decision_schema = _to_gemini_schema(build_agent_decision_schema(registry), allow_additional_properties=False)
    assert decision_schema["required"] == ["action", "tool_name", "arguments_json", "response", "user_status"]
    assert "arguments_json" in decision_schema["properties"]
    assert "anyOf" not in decision_schema["properties"]["tool_name"]

    # Gemini SDK accepts the compact AgentDecision schema cleanly without branching explosion.
    from google.genai import _transformers
    converted = _transformers.t_schema(None, decision_schema)
    assert "arguments_json" in converted.properties

    parsed = AgentDecision.model_validate_json(
        json.dumps({
            "action": "tool",
            "tool_name": "web_search",
            "arguments_json": json.dumps({"query": "latest academic publishing policy updates 2026", "max_results": None}),
            "response": "",
            "user_status": "Searching the web...",
        })
    )
    assert parsed.arguments == {"query": "latest academic publishing policy updates 2026"}


def test_empty_and_missing_query_rejected_before_handler_and_allow_corrected_retry():
    called_queries = []
    web_tool = ResearchTool(
        "web_search",
        "Search web",
        lambda query, max_results=5: called_queries.append(query) or {
            "query": query,
            "provider": "tavily",
            "result_count": 1,
            "results": [{"index": 1, "title": "Policy", "url": "https://example.org/policy", "domain": "example.org", "snippet": "Policy details."}],
        },
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string"}, "max_results": {"type": "integer"}},
            "required": ["query"],
        },
    )

    class CapturingProvider(FakeProvider):
        def generate(self, prompt, **kwargs):
            self.response_schemas = getattr(self, "response_schemas", [])
            self.response_schemas.append(kwargs.get("response_schema"))
            return super().generate(prompt, **kwargs)

    # First call passes {} (invalid_query), corrected retry supplies valid query.
    provider = CapturingProvider(
        decisions=[
            {"action": "tool", "tool_name": "web_search", "arguments": {}},
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "academic policy 2026"}},
            {"action": "final", "response": ""},
        ],
        stream_chunks=["Updated policy findings [1]."],
    )
    graph = create_research_agent(provider, ResearchToolRegistry([web_tool]), max_iterations=5)
    events = list(ResearchAgentRuntime(graph).stream("policy updates", context={}, thread_id="t-retry"))

    assert called_queries == ["academic policy 2026"]
    assert "Missing required argument: query" in provider.prompts[1]
    statuses = [e["data"]["status"] for e in events if e["event"] == "agent_status"]
    assert "Search failed: missing query." in statuses
    tool_results = [e["data"] for e in events if e["event"] == "tool_result"]
    assert tool_results[0]["status"] == "failed"
    assert tool_results[1]["status"] == "completed"
    complete = [e["data"] for e in events if e["event"] == "message_complete"][-1]
    assert complete["status"] == "completed"
    assert complete["sources"][0]["url"] == "https://example.org/policy"

    # Empty whitespace query is rejected before handler and stops after 2nd invalid query.
    called_queries.clear()
    empty_provider = CapturingProvider(
        decisions=[
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "   "}},
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "\t\n"}},
        ],
        stream_chunks=[],
    )
    empty_graph = create_research_agent(empty_provider, ResearchToolRegistry([web_tool]), max_iterations=5)
    empty_events = list(ResearchAgentRuntime(empty_graph).stream("policy updates", context={}, thread_id="t-empty-q"))
    assert called_queries == []
    assert "Empty required argument: query" in empty_provider.prompts[1]
    empty_complete = [e["data"] for e in empty_events if e["event"] == "message_complete"][-1]
    assert empty_complete["status"] == "tool_validation_failed"


def test_repeated_identical_invalid_calls_are_bounded():
    calls = []
    web_tool = ResearchTool(
        "web_search",
        "Search web",
        lambda query: calls.append(query),
        parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    )
    # Provider tries the exact same empty arguments repeatedly.
    provider = FakeProvider(
        decisions=[{"action": "tool", "tool_name": "web_search", "arguments": {}}] * 5,
        stream_chunks=[],
    )
    graph = create_research_agent(provider, ResearchToolRegistry([web_tool]), max_iterations=5)
    events = list(ResearchAgentRuntime(graph).stream("news today", context={}, thread_id="t-loop"))

    assert calls == []
    # Stops on the 2nd identical invalid call instead of burning all 5 iterations.
    assert len(provider.prompts) == 2
    complete = [e["data"] for e in events if e["event"] == "message_complete"][-1]
    assert complete["status"] == "tool_validation_failed"
    assert "web search failed" in complete["content"].lower()


def test_search_failure_never_produces_false_current_news_success():
    def broken_search(query):
        raise WebSearchError("External web search failed.")

    web_tool = ResearchTool(
        "web_search",
        "Search web",
        broken_search,
        parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    )
    # Model tries to emit a generic unverified answer without mentioning search failure.
    provider = FakeProvider(
        decisions=[
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "latest AI news 2026"}},
            {"action": "final", "response": ""},
        ],
        stream_chunks=["Recent updates include many advancements across AI models in 2026."],
    )
    graph = create_research_agent(provider, ResearchToolRegistry([web_tool]), max_iterations=4)
    events = list(ResearchAgentRuntime(graph).stream("latest AI news 2026", context={}, thread_id="t-honest"))

    complete = [e["data"] for e in events if e["event"] == "message_complete"][-1]
    assert "external web search failed" in complete["content"].lower()
    assert "general background (not from live web search)" in complete["content"].lower()
    assert "sources" not in complete


def test_existing_project_toolset_schema_valid_for_gemini(monkeypatch):
    class FakeChatRepo:
        def list_paper_records(self, project_id):
            return [{"id": "p1", "filename": "a.pdf", "status": "uploaded", "analysis_id": None, "file_path": "/tmp/a.pdf"}]

    monkeypatch.setattr(agent_service, "PostgresResearchChatRepository", FakeChatRepo)
    monkeypatch.setattr(agent_service, "_services", lambda: (None, SimpleNamespace(provider=object()), None, None, None))
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "true")
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-secret")

    import research_core.agents.graph as graph_mod
    captured = {}
    monkeypatch.setattr(
        graph_mod,
        "create_research_agent",
        lambda provider, registry, **kwargs: captured.setdefault("registry", registry) or SimpleNamespace(stream=lambda *a, **kw: iter([])),
    )
    agent_service.build_project_agent(
        owner_id="owner-1",
        project={"id": "proj-1", "external_id": "ext-1", "name": "Proj"},
        scope="project",
        selected_paper_ids=[],
        web_search_enabled=True,
    )
    decision_schema = _to_gemini_schema(build_agent_decision_schema(captured["registry"]), allow_additional_properties=False)
    from google.genai import _transformers
    from research_core.providers.llm.gemini import validate_gemini_schema_complexity
    validate_gemini_schema_complexity(decision_schema)
    converted = _transformers.t_schema(None, decision_schema)
    assert "arguments_json" in converted.properties
    tool_names = {d["name"]: d["parameters"] for d in captured["registry"].descriptions()}
    assert "query" in tool_names["web_search"]["properties"]
    for tool_desc_name in ("analyze_paper", "compare_research_papers", "save_research_note"):
        assert tool_desc_name in tool_names


def test_web_search_failure_classification_and_retry_policies(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-secret")

    def http_error(status_code, text=""):
        err = requests.HTTPError(f"{status_code} Error")
        err.response = SimpleNamespace(status_code=status_code, text=text)
        return err

    # 1. Authentication failure: no retry, provider blocked on subsequent call.
    auth_calls = []
    class AuthSession:
        def post(self, *args, **kwargs):
            auth_calls.append(1)
            raise http_error(401, "Invalid API key")

    auth_svc = WebSearchService(provider="tavily", session=AuthSession(), sleep=lambda _: None)
    with pytest.raises(WebSearchError) as auth_exc:
        auth_svc.search("query 1")
    assert auth_exc.value.category == "authentication_failed"
    assert len(auth_calls) == 1
    with pytest.raises(WebSearchError) as blocked_exc:
        auth_svc.search("query 2")
    assert blocked_exc.value.category == "authentication_failed"
    assert len(auth_calls) == 1

    # 2. Quota exhaustion: no retry, provider blocked on subsequent call.
    quota_calls = []
    class QuotaSession:
        def post(self, *args, **kwargs):
            quota_calls.append(1)
            raise http_error(429, "Daily quota exceeded for project")

    quota_svc = WebSearchService(provider="tavily", session=QuotaSession(), sleep=lambda _: None)
    with pytest.raises(WebSearchError) as quota_exc:
        quota_svc.search("query 1")
    assert quota_exc.value.category == "quota_exceeded"
    assert len(quota_calls) == 1
    with pytest.raises(WebSearchError) as quota_blocked:
        quota_svc.search("query 2")
    assert quota_blocked.value.category == "quota_exceeded"
    assert len(quota_calls) == 1

    # 3. Temporary rate limit: bounded retry succeeds on 2nd attempt.
    rate_calls = []
    class RateLimitSession:
        def post(self, *args, **kwargs):
            rate_calls.append(1)
            if len(rate_calls) == 1:
                raise http_error(429, "Rate limit exceeded, retry shortly")
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: {"results": [{"title": "OK", "url": "https://example.org/ok", "content": "Fine"}]},
            )

    rate_svc = WebSearchService(provider="tavily", session=RateLimitSession(), sleep=lambda _: None)
    rate_res = rate_svc.search("query")
    assert len(rate_calls) == 2
    assert rate_res["status"] == "succeeded"

    # 4. Timeout: at most 1 retry.
    timeout_calls = []
    class TimeoutSession:
        def post(self, *args, **kwargs):
            timeout_calls.append(1)
            raise requests.Timeout("timed out")

    timeout_svc = WebSearchService(provider="tavily", session=TimeoutSession(), sleep=lambda _: None)
    with pytest.raises(WebSearchError) as timeout_exc:
        timeout_svc.search("query")
    assert timeout_exc.value.category == "timeout"
    assert len(timeout_calls) == 2


def test_empty_search_distinguished_from_failure_and_does_not_retry():
    search_calls = []

    def empty_search(query):
        search_calls.append(query)
        return {"status": "no_results", "query": query, "provider": "tavily", "result_count": 0, "results": []}

    web_tool = ResearchTool(
        "web_search",
        "Search web",
        empty_search,
        parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    )
    # Even if model asks to call web_search twice after no_results, it must not retry automatically.
    provider = FakeProvider(
        decisions=[
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "obscure query xyz"}},
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "another try"}},
            {"action": "final", "response": ""},
        ],
        stream_chunks=["Here is some general background about the topic."],
    )
    graph = create_research_agent(provider, ResearchToolRegistry([web_tool]), max_iterations=4)
    events = list(ResearchAgentRuntime(graph).stream("obscure query xyz", context={}, thread_id="t-empty"))

    assert len(search_calls) == 1
    statuses = [e["data"]["status"] for e in events if e["event"] == "agent_status"]
    assert "No external sources found." in statuses
    tool_results = [e["data"] for e in events if e["event"] == "tool_result"]
    assert tool_results[0]["status"] == "no_results"
    assert tool_results[0]["result_count"] == 0
    complete = [e["data"] for e in events if e["event"] == "message_complete"][-1]
    assert "no usable sources" in complete["content"].lower()
    assert "general background (not from live web search)" in complete["content"].lower()
    assert "sources" not in complete


def test_global_citation_numbering_across_multiple_searches_with_overlapping_urls():
    responses = [
        {
            "status": "succeeded",
            "query": "first query",
            "provider": "tavily",
            "result_count": 2,
            "results": [
                {"index": 1, "title": "Paper A", "url": "https://arxiv.org/abs/1", "domain": "arxiv.org", "snippet": "A"},
                {"index": 2, "title": "Paper B", "url": "https://arxiv.org/abs/2", "domain": "arxiv.org", "snippet": "B"},
            ],
        },
        {
            "status": "succeeded",
            "query": "second query",
            "provider": "tavily",
            "result_count": 2,
            "results": [
                {"index": 1, "title": "Paper B", "url": "https://arxiv.org/abs/2", "domain": "arxiv.org", "snippet": "B"},
                {"index": 2, "title": "Paper C", "url": "https://arxiv.org/abs/3", "domain": "arxiv.org", "snippet": "C"},
            ],
        },
    ]

    web_tool = ResearchTool(
        "web_search",
        "Search web",
        lambda query: responses.pop(0),
        parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    )
    provider = FakeProvider(
        decisions=[
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "first query"}},
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "second query"}},
            {"action": "final", "response": ""},
        ],
        stream_chunks=["Combined [1], [2], and [3]."],
    )
    graph = create_research_agent(provider, ResearchToolRegistry([web_tool]), max_iterations=5)
    events = list(ResearchAgentRuntime(graph).stream("Compare A B C", context={}, thread_id="t-ledger"))

    # Final prompt includes GLOBAL SOURCE LEDGER with deduplicated global indices 1, 2, 3.
    assert "GLOBAL SOURCE LEDGER" in provider.prompts[-1]
    assert '"index": 3' in provider.prompts[-1]
    complete = [e["data"] for e in events if e["event"] == "message_complete"][-1]
    assert [(s["index"], s["url"]) for s in complete["sources"]] == [
        (1, "https://arxiv.org/abs/1"),
        (2, "https://arxiv.org/abs/2"),
        (3, "https://arxiv.org/abs/3"),
    ]


def test_tool_argument_validation_rejects_unexpected_sibling_and_invalid_types():
    calls = []
    web_tool = ResearchTool(
        "web_search",
        "Search web",
        lambda query, max_results=5: calls.append((query, max_results)) or {"status": "no_results", "result_count": 0, "results": []},
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string"}, "max_results": {"type": "integer"}},
            "required": ["query"],
        },
    )
    sibling_tool = ResearchTool(
        "analyze_paper",
        "Analyze paper",
        lambda paper_id: {"paper_id": paper_id},
        parameters={"type": "object", "properties": {"paper_id": {"type": "string"}}, "required": ["paper_id"]},
    )

    # 1. Non-empty sibling parameter rejected, 2. Invalid type rejected, 3. Empty sibling placeholder tolerated + valid args succeed.
    provider = FakeProvider(
        decisions=[
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "ai", "paper_id": "p1"}},
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": 123}},
            {"action": "tool", "tool_name": "web_search", "arguments": {"query": "valid query", "max_results": 3, "paper_id": ""}},
            {"action": "final", "response": ""},
        ],
        stream_chunks=["External web search returned no usable sources."],
    )
    graph = create_research_agent(provider, ResearchToolRegistry([web_tool, sibling_tool]), max_iterations=5)
    events = list(ResearchAgentRuntime(graph).stream("test args", context={}, thread_id="t-args"))

    assert calls == [("valid query", 3)]
    assert "Unexpected argument: paper_id" in provider.prompts[1]
    assert "Invalid type for argument 'query'" in provider.prompts[2]
    assert [e["data"]["status"] for e in events if e["event"] == "tool_result"] == ["failed", "failed", "no_results"]


def test_partial_cancelled_and_failed_responses_preserve_sources_and_cancel_handles_completed(monkeypatch):
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "true")
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-secret")

    saved = []

    class Repo:
        def get_conversation(self, owner, conv_id):
            return {"id": conv_id, "project_id": None, "scope": "general", "selected_paper_ids": [], "web_search_enabled": True}
        def get_message_by_client_id(self, *args): return None
        def save_message(self, conv_id, role, content, **kwargs):
            row = {"id": f"{role}-1", "role": role, "content": content, "status": kwargs.get("status"), "metadata": kwargs.get("metadata") or {}}
            saved.append(row)
            return row
        def save_execution(self, *args): return "exec-1"
        def get_execution(self, owner, conv_id, exec_id):
            return {"id": exec_id, "status": "completed"}
        def get_recent_messages(self, *args, **kwargs): return []
        def finish_execution(self, *args, **kwargs): pass

    monkeypatch.setattr(workspace, "_repository", Repo)
    monkeypatch.setattr(workspace, "_checkpointer_context", lambda: nullcontext(SimpleNamespace(setup=lambda: None)))
    monkeypatch.setattr(workspace, "_CHECKPOINTER_READY", True)

    sources = [{"index": 1, "title": "Source 1", "url": "https://example.org/1", "domain": "example.org", "snippet": "S1"}]

    class FailingMidStreamRuntime:
        def stream(self, *args, **kwargs):
            yield {"event": "tool_result", "data": {"tool": "web_search", "status": "completed", "sources": sources}}
            yield {"event": "message_delta", "data": {"content": "Partial answer "}}
            raise RuntimeError("mid-stream failure")

    monkeypatch.setattr(agent_service, "build_general_agent", lambda **kwargs: FailingMidStreamRuntime())
    response = workspace.stream_chat("conv-1", ChatRequest(message="Search"), "owner-1")
    body = _read_sse(response)
    assert "Partial answer " in body
    assert saved[-1]["status"] == "failed"
    assert saved[-1]["metadata"]["sources"] == sources

    # Completed-before-cancel returns gracefully instead of failing.
    cancel_result = workspace.cancel_execution("conv-1", "exec-1", "owner-1")
    assert cancel_result == {"execution_id": "exec-1", "status": "completed"}
