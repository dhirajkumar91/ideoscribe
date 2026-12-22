"""Tests verifying existing Research Conversation Chat integrates with Master Supervisor & RoleBasedModelRouter."""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import nullcontext

import httpx
import pytest
from fastapi import HTTPException

import api.routes.research_workspace as workspace
import api.services.research_agent as agent_service
from api.schemas.research_workspace import ChatRequest
from research_core.exceptions import ProviderConfigurationError
from research_core.providers.llm import GroqProvider, OpenRouterProvider, RoleBasedModelRouter, SambaNovaProvider
from research_core.providers.llm.base import LLMResponse
from research_core.providers.llm.errors import ClassifiedProviderError
from research_core.providers.llm.registry import ProviderRegistry, get_provider_registry
from research_core.services.chat import DirectChatService, ResearchChatOrchestrator


def _read_sse(response) -> str:
    async def _collect():
        parts = [
            part.decode("utf-8") if isinstance(part, bytes) else part
            async for part in response.body_iterator
        ]
        return "".join(parts)

    return asyncio.run(_collect())


def _parse_sse_events(raw_sse: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    cur_ev = ""
    for line in raw_sse.splitlines():
        if line.startswith("event:"):
            cur_ev = line[6:].strip()
        elif line.startswith("data:") and cur_ev:
            events.append((cur_ev, json.loads(line[5:].strip())))
            cur_ev = ""
    return events


class _FakeTransport(httpx.BaseTransport):
    def __init__(self, handler):
        self._handler = handler

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return self._handler(request)


class _FakeChatRepo:
    def __init__(
        self,
        *,
        scope: str = "project",
        with_project: bool = True,
        active_gap_id: str | None = None,
        web_search_enabled: bool = False,
    ) -> None:
        self.scope = scope
        self.with_project = with_project
        self.active_gap_id = active_gap_id
        self.web_search_enabled = web_search_enabled
        self.saved: list[dict] = []
        self.finished: list[dict] = []

    def get_conversation(self, owner, conversation_id):
        if owner != "owner-1":
            return None
        return {
            "id": conversation_id,
            "project_id": "proj-1" if self.with_project else None,
            "scope": self.scope,
            "selected_paper_ids": ["p1"] if self.scope == "selected" else [],
            "web_search_enabled": self.web_search_enabled,
            "research_gap_id": self.active_gap_id,
        }

    def get_project_by_id(self, owner, project_id):
        if owner != "owner-1" or project_id != "proj-1":
            return None
        return {"id": "proj-1", "external_id": "ext-proj-1", "name": "Dysarthria Study"}

    def get_message_by_client_id(self, *args):
        return None

    def save_message(self, conversation_id, role, content, **kwargs):
        row = {"id": f"{role}-{len(self.saved)+1}", "role": role, "content": content, **kwargs}
        self.saved.append(row)
        return row

    def save_execution(self, *args):
        return "exec-orch-1"

    def get_recent_messages(self, owner, conv_id, limit=12):
        return [
            {"id": "h-1", "role": "user", "content": "Earlier message in history"},
            {"id": "h-2", "role": "assistant", "content": "Earlier answer in history"},
        ]

    def list_paper_records(self, project_id):
        return [
            {"id": "p1", "filename": "paper_1.pdf", "status": "analyzed", "analysis_id": "an-1", "file_path": "/tmp/p1.pdf"},
        ]

    def finish_execution(self, *args, **kwargs):
        self.finished.append(kwargs)


def _setup_fake_gateway_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_key_001")
    monkeypatch.setenv("SAMBANOVA_API_KEY", "sn_fake_key_001")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-fake_key_001")
    monkeypatch.setenv("OPENROUTER_FAST_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeGeminiKey001")
    monkeypatch.setenv("LLM_FREE_TIER_ONLY", "true")
    monkeypatch.setenv("LLM_ALLOW_PAID_REQUESTS", "false")
    get_provider_registry(reset=True)


def test_direct_chat_routes_via_role_based_router_not_gemini(monkeypatch: pytest.MonkeyPatch):
    _setup_fake_gateway_keys(monkeypatch)
    repo = _FakeChatRepo(scope="general", with_project=False)
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    monkeypatch.setattr(
        "research_core.providers.llm.gemini.GeminiProvider.generate_stream",
        lambda *a, **kw: pytest.fail("Gemini must NOT run directly when Groq Qwen primary is available"),
    )

    seen_models: list[str] = []

    def _groq_stream_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_models.append(body["model"])
        sse = (
            'data: {"choices":[{"delta":{"content":"CNN stands for "}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"Convolutional Neural Network."}}],"usage":{"prompt_tokens":10,"completion_tokens":8,"total_tokens":18}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=sse.encode("utf-8"))

    # Inject mock httpx client into GroqProvider created by ProviderRegistry
    orig_create = ProviderRegistry.create_provider

    def _patched_create(self, provider, **kwargs):
        if provider == "groq":
            return GroqProvider(
                api_key="gsk_fake_key_001",
                model=kwargs.get("model") or "qwen/qwen3.8-27b",
                quota_manager=self.quota_manager,
                health_tracker=self.health_tracker,
                usage_tracker=self.usage_tracker,
                http_client=httpx.Client(transport=_FakeTransport(_groq_stream_handler)),
            )
        return orig_create(self, provider, **kwargs)

    monkeypatch.setattr(ProviderRegistry, "create_provider", _patched_create)

    resp = workspace.stream_chat("conv-direct", ChatRequest(message="What is a CNN?"), "owner-1")
    events = _parse_sse_events(_read_sse(resp))

    assert seen_models == ["qwen/qwen3.8-27b"]
    complete = next(d for name, d in events if name == "message_complete")
    assert complete["selected_supervisor"] == "master_supervisor"
    assert complete["selected_provider"] == "groq"
    assert complete["selected_model"] == "qwen/qwen3.8-27b"
    assert complete["token_usage"]["total_tokens"] == 18
    assert repo.saved[-1]["metadata"]["selected_provider"] == "groq"


def test_research_and_development_chat_route_through_master_supervisor_and_history(monkeypatch: pytest.MonkeyPatch):
    _setup_fake_gateway_keys(monkeypatch)
    repo = _FakeChatRepo(scope="project", with_project=True)
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    monkeypatch.setattr(workspace, "_checkpointer_context", lambda: nullcontext(type("C", (), {"setup": lambda self: None})()))
    monkeypatch.setattr("research_core.services.chat.orchestration_bridge.ResearchChatOrchestrator._get_orch_repo", lambda self: None)
    monkeypatch.setattr("research_core.services.chat.orchestration_bridge._load_authorized_development_context", lambda **_kw: {"development_workspace_id": "ws-1", "current_stage": "hypothesis"})
    monkeypatch.setattr(
        "research_core.providers.llm.gemini.GeminiProvider.generate",
        lambda *a, **kw: pytest.fail("Gemini must NOT run directly on normal multi-agent research path"),
    )

    recorded_calls: list[dict] = []

    class FakeRoutedRuntime:
        def __init__(self, provider, role, context=None):
            self.provider = provider
            self.role = role
            self.context = context

        def stream(self, message, *, context, history, thread_id, cancel_event=None):
            recorded_calls.append({
                "message": message,
                "provider_name": getattr(self.provider, "provider_name", None),
                "model": getattr(self.provider, "model", None),
                "role": self.role,
                "history": history,
                "context": context,
            })
            yield {"event": "agent_status", "data": {"status": "Synthesizing"}}
            yield {"event": "message_delta", "data": {"content": "Master-orchestrated answer."}}
            yield {"event": "message_complete", "data": {"content": "Master-orchestrated answer.", "status": "completed"}}

    def _fake_build_project_agent(**kwargs):
        return FakeRoutedRuntime(kwargs["provider"], kwargs["role"]), repo, {"scope": kwargs["scope"], "papers": [{"paper_id": "p1"}]}

    monkeypatch.setattr(agent_service, "build_project_agent", _fake_build_project_agent)

    # 1) General research gap prompt -> research_supervisor + gap_researcher (Groq GPT-OSS 120B)
    r1 = workspace.stream_chat("conv-res", ChatRequest(message="Discover research gaps across my uploaded papers"), "owner-1")
    e1 = _parse_sse_events(_read_sse(r1))
    c1 = next(d for name, d in e1 if name == "message_complete")
    assert c1["selected_supervisor"] == "research_supervisor"
    assert c1["selected_specialist"] == "gap_researcher"
    assert c1["selected_provider"] == "groq"
    assert c1["selected_model"] == "openai/gpt-oss-120b"
    assert len(recorded_calls[0]["history"]) == 2

    # 2) Development prompt -> development_supervisor (Groq Qwen 27B primary)
    r2 = workspace.stream_chat("conv-dev", ChatRequest(message="Design a custom model architecture and methodology for this hypothesis"), "owner-1")
    e2 = _parse_sse_events(_read_sse(r2))
    c2 = next(d for name, d in e2 if name == "message_complete")
    assert c2["selected_supervisor"] == "development_supervisor"
    assert c2["selected_provider"] == "groq"
    assert c2["selected_model"] == "qwen/qwen3.8-27b"
    assert recorded_calls[1]["context"]["orchestration"]["supervisor"] == "development_supervisor"


def test_provider_failure_fallback_and_permitted_gemini_fallback(monkeypatch: pytest.MonkeyPatch):
    _setup_fake_gateway_keys(monkeypatch)
    repo = _FakeChatRepo(scope="general", with_project=False, web_search_enabled=True)
    monkeypatch.setattr("research_core.services.chat.orchestration_bridge.web_search_is_configured", lambda: True, raising=False)
    monkeypatch.setattr("api.routes.research_workspace.web_search_is_configured", lambda: True)
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    monkeypatch.setattr(workspace, "_checkpointer_context", lambda: nullcontext(type("C", (), {"setup": lambda self: None})()))
    monkeypatch.setattr("research_core.services.chat.orchestration_bridge.ResearchChatOrchestrator._get_orch_repo", lambda self: None)

    # Case A: Groq raises rate_limited before tokens -> falls back to OpenRouter free or Gemini cleanly!
    calls: list[tuple[str, str]] = []

    class FakeRuntimeWithFallback:
        def __init__(self, provider):
            self.provider = provider

        def stream(self, message, **_kw):
            calls.append((self.provider.provider_name, self.provider.model))
            if self.provider.provider_name == "groq":
                raise ClassifiedProviderError(
                    "Groq rate limit reached",
                    category="rate_limited",
                    provider="groq",
                    model=self.provider.model,
                    http_status=429,
                    retryable=True,
                )
            yield {"event": "message_delta", "data": {"content": "Recovered via free fallback."}}
            yield {"event": "message_complete", "data": {"content": "Recovered via free fallback.", "status": "completed"}}

    monkeypatch.setattr(agent_service, "build_general_agent", lambda **kw: FakeRuntimeWithFallback(kw["provider"]))

    resp = workspace.stream_chat("conv-fb", ChatRequest(message="Search recent dysarthria benchmarks online", web_search_enabled=True), "owner-1")
    events = _parse_sse_events(_read_sse(resp))
    complete = next(d for name, d in events if name == "message_complete")
    assert calls[0][0] == "groq"
    assert len(calls) >= 2
    assert complete["selected_provider"] in {"openrouter", "sambanova", "gemini"}
    assert complete["fallback_attempts"] >= 1

    # Case B: When gateway providers are unconfigured, Gemini remains permitted fallback
    # (a local .env may also hold numbered keys such as GROQ_API_KEY1)
    for name in [n for n in os.environ if n.startswith("GROQ_API_KEY")]:
        monkeypatch.delenv(name)
    monkeypatch.delenv("SAMBANOVA_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_FAST_MODEL", raising=False)
    reg = get_provider_registry(reset=True)
    router = RoleBasedModelRouter(reg)
    sel = router.select(role="research_supervisor", requires_structured_output=True, requires_tool_calling=True, requires_streaming=True)
    assert sel.provider_name == "gemini"


def test_cancellation_free_tier_enforcement_and_auth_isolation(monkeypatch: pytest.MonkeyPatch):
    _setup_fake_gateway_keys(monkeypatch)
    # Free-tier enforcement blocks paid OpenRouter model
    with pytest.raises(ProviderConfigurationError):
        OpenRouterProvider(api_key="sk-or-fake_key_001", model="openai/gpt-4o", free_tier_only=True)

    # Authorization rejects foreign owner cleanly with 404 before any orchestration
    repo = _FakeChatRepo(scope="project", with_project=True)
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    with pytest.raises(HTTPException) as exc:
        workspace.stream_chat("conv-auth", ChatRequest(message="Compare my papers"), "attacker-2")
    assert exc.value.status_code == 404

    # Cancellation stops stream mid-way without duplicate completion
    repo_cancel = _FakeChatRepo(scope="general", with_project=False, web_search_enabled=True)
    monkeypatch.setattr(workspace, "_repository", lambda: repo_cancel)
    monkeypatch.setattr("api.routes.research_workspace.web_search_is_configured", lambda: True)

    class CancelRuntime:
        def stream(self, message, *, cancel_event=None, **_kw):
            yield {"event": "message_delta", "data": {"content": "Partial token"}}
            if cancel_event is not None:
                cancel_event.set()
            yield {"event": "message_complete", "data": {"content": "Partial token", "status": "cancelled"}}

    monkeypatch.setattr(workspace, "_checkpointer_context", lambda: nullcontext(type("C", (), {"setup": lambda self: None})()))
    monkeypatch.setattr("research_core.services.chat.orchestration_bridge.ResearchChatOrchestrator._get_orch_repo", lambda self: None)
    monkeypatch.setattr(agent_service, "build_general_agent", lambda **kw: CancelRuntime())
    resp = workspace.stream_chat("conv-cancel", ChatRequest(message="Search external research papers"), "owner-1")
    events = _parse_sse_events(_read_sse(resp))
    complete = [d for name, d in events if name == "message_complete"]
    assert len(complete) == 1
    assert complete[0]["status"] == "cancelled"
    assert repo_cancel.saved[-1]["status"] == "cancelled"
