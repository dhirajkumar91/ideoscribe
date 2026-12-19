"""Tests for compact Gemini AgentDecision schema, error taxonomy, retry/fallback rules, DNS diagnostics, and SSE errors."""

from __future__ import annotations

import json
import os
from contextlib import nullcontext
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

import api.routes.research_workspace as workspace_routes
import api.services.research_agent as agent_service
from api.schemas.research_workspace import ChatRequest
from research_core.agents.graph import (
    AgentDecision,
    GeminiDecisionOutput,
    build_agent_decision_schema,
    create_research_agent,
)
from research_core.agents.registry import ResearchTool, ResearchToolRegistry
from research_core.agents.runtime import ResearchAgentRuntime
from research_core.exceptions import ProviderGenerationError
from research_core.providers.llm.gemini import (
    GeminiProvider,
    validate_gemini_schema_complexity,
)


class _APIError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class _FakeModels:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def generate_content_stream(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return iter(outcome)


class _FakeClient:
    def __init__(self, outcomes):
        self.models = _FakeModels(outcomes)


def test_compact_decision_schema_avoids_branching_even_with_65_tools():
    tools = [
        ResearchTool(
            f"tool_{i}",
            f"Tool {i}",
            lambda arg_a="", arg_b="", arg_c="": {"i": 1},
            parameters={
                "type": "object",
                "properties": {
                    f"param_{i}_a": {"type": "string"},
                    f"param_{i}_b": {"type": "integer"},
                },
                "required": [f"param_{i}_a"],
            },
        )
        for i in range(65)
    ]
    registry = ResearchToolRegistry(tools)
    schema = build_agent_decision_schema(registry)

    assert set(schema["required"]) == {"action", "tool_name", "arguments_json", "response", "user_status"}
    assert set(schema["properties"].keys()) == {"action", "tool_name", "arguments_json", "response", "user_status"}
    assert schema["additionalProperties"] is False
    assert "anyOf" not in json.dumps(schema)

    validate_gemini_schema_complexity(schema)
    validate_gemini_schema_complexity(GeminiDecisionOutput.model_json_schema())

    from google.genai import _transformers

    converted = _transformers.t_schema(None, schema)
    assert converted is not None
    assert "arguments_json" in converted.properties


def test_local_schema_complexity_guard_rejects_excessive_optional_properties_before_api_call():
    bloated = {
        "type": "object",
        "properties": {
            "arguments": {
                "type": "object",
                "properties": {f"opt_{i}": {"type": "string"} for i in range(35)},
            }
        },
        "required": ["arguments"],
    }
    client = _FakeClient([SimpleNamespace(text='{"ok": true}')])
    provider = GeminiProvider(client=client, model="primary", fallback_model="fallback", request_interval=0, sleep=lambda _: None)

    with pytest.raises(ProviderGenerationError) as caught:
        provider.generate("prompt", response_mime_type="application/json", response_schema=bloated)

    assert caught.value.diagnostics["provider_error_classification"] == "invalid_structured_output_schema"
    assert caught.value.diagnostics["retryable"] is False
    assert len(client.models.calls) == 0


def test_agent_decision_parsing_validation_and_tool_rejection():
    valid = AgentDecision.model_validate_json(
        json.dumps(
            {
                "action": "tool",
                "tool_name": "web_search",
                "arguments_json": '{"query": "dysarthric speech conformer", "max_results": 4}',
                "response": "",
                "user_status": "Searching external literature...",
            }
        )
    )
    assert valid.tool_name == "web_search"
    assert valid.arguments == {"query": "dysarthric speech conformer", "max_results": 4}

    with pytest.raises(ValidationError):
        AgentDecision.model_validate_json(
            json.dumps(
                {
                    "action": "tool",
                    "tool_name": "web_search",
                    "arguments_json": "{not-valid-json",
                    "response": "",
                    "user_status": "bad",
                }
            )
        )

    with pytest.raises(ValidationError):
        AgentDecision.model_validate_json(
            json.dumps(
                {
                    "action": "tool",
                    "tool_name": "web_search",
                    "arguments_json": '["array-not-object"]',
                    "response": "",
                    "user_status": "bad",
                }
            )
        )

    class _StubProvider:
        model = "stub"

        def __init__(self, payload):
            self.payload = payload

        def generate(self, prompt, **kwargs):
            return SimpleNamespace(text=self.payload, model="stub", provider="stub")

    registry = ResearchToolRegistry(
        [
            ResearchTool(
                "lookup",
                "Lookup",
                lambda paper_id: {"paper_id": paper_id},
                parameters={"type": "object", "properties": {"paper_id": {"type": "string"}}, "required": ["paper_id"]},
            )
        ]
    )

    unknown_tool_graph = create_research_agent(
        _StubProvider(
            json.dumps(
                {
                    "action": "tool",
                    "tool_name": "nonexistent_tool",
                    "arguments_json": "{}",
                    "response": "",
                    "user_status": "Running",
                }
            )
        ),
        registry,
    )
    events = list(ResearchAgentRuntime(unknown_tool_graph).stream("test", context={}, thread_id="t-unk"))
    assert events[-1]["data"]["status"] == "tool_unavailable"


def test_gemini_400_schema_error_and_auth_error_do_not_retry_or_fallback():
    schema_exc = _APIError(
        "400 INVALID_ARGUMENT: The specified schema produces a constraint that has too much branching for serving.",
        status_code=400,
    )
    client = _FakeClient([schema_exc, SimpleNamespace(text="should not reach fallback")])
    sleeps = []
    provider = GeminiProvider(
        client=client,
        model="gemini-primary",
        fallback_model="gemini-fallback",
        max_retries=3,
        request_interval=0,
        sleep=sleeps.append,
    )
    with pytest.raises(ProviderGenerationError) as caught:
        provider.generate("prompt")

    assert caught.value.__cause__ is schema_exc
    assert caught.value.diagnostics["provider_error_classification"] == "invalid_structured_output_schema"
    assert caught.value.diagnostics["retryable"] is False
    assert len(client.models.calls) == 1
    assert sleeps == []

    auth_exc = _APIError("401 PERMISSION_DENIED: API key not valid", status_code=401)
    auth_client = _FakeClient([auth_exc, SimpleNamespace(text="nope")])
    auth_provider = GeminiProvider(
        client=auth_client,
        model="gemini-primary",
        fallback_model="gemini-fallback",
        max_retries=3,
        request_interval=0,
        sleep=lambda _: None,
    )
    with pytest.raises(ProviderGenerationError) as auth_caught:
        auth_provider.generate("prompt")
    assert auth_caught.value.diagnostics["provider_error_classification"] == "authentication_failed"
    assert len(auth_client.models.calls) == 1


def test_dns_connect_error_and_timeout_receive_bounded_jittered_retries():
    dns_exc = httpx.ConnectError("[Errno 11001] getaddrinfo failed")
    client = _FakeClient([dns_exc, dns_exc, SimpleNamespace(text='{"ok": true}')])
    sleeps = []
    provider = GeminiProvider(
        client=client,
        model="gemini-primary",
        fallback_model="",
        max_retries=3,
        request_interval=0,
        sleep=sleeps.append,
    )
    res = provider.generate("hello")
    assert res.text == '{"ok": true}'
    assert len(client.models.calls) == 3
    assert len(sleeps) == 2

    # Exhausted DNS retries preserve exact cause, diagnostics, and host info
    fail_client = _FakeClient([dns_exc, dns_exc])
    fail_provider = GeminiProvider(
        client=fail_client,
        model="gemini-primary",
        fallback_model="",
        max_retries=2,
        request_interval=0,
        sleep=lambda _: None,
    )
    with pytest.raises(ProviderGenerationError) as caught:
        fail_provider.generate("hello")
    assert caught.value.__cause__ is dns_exc
    assert caught.value.diagnostics["provider_error_classification"] == "network_or_dns_failure"
    assert caught.value.diagnostics["retryable"] is True
    assert caught.value.diagnostics["endpoint_host"] == "generativelanguage.googleapis.com"
    assert len(fail_client.models.calls) == 2


def test_sse_stream_emits_structured_safe_error_event_on_provider_failure(monkeypatch):
    saved_messages = []
    finished = []

    class FakeRepo:
        def get_conversation(self, owner, conv_id):
            return {"id": conv_id, "project_id": None, "scope": "general", "selected_paper_ids": [], "web_search_enabled": False}

        def get_message_by_client_id(self, *args):
            return None

        def save_message(self, conv_id, role, content, **kwargs):
            row = {"id": f"{role}-1", "role": role, "content": content, "status": kwargs.get("status"), "metadata": kwargs.get("metadata") or {}}
            saved_messages.append(row)
            return row

        def save_execution(self, *args):
            return "exec-dns-1"

        def get_recent_messages(self, *args, **kwargs):
            return []

        def finish_execution(self, execution_id, **kwargs):
            finished.append({"execution_id": execution_id, **kwargs})

    monkeypatch.setattr(workspace_routes, "_repository", FakeRepo)
    monkeypatch.setattr(workspace_routes, "_checkpointer_context", lambda: nullcontext(SimpleNamespace(setup=lambda: None)))
    monkeypatch.setattr(workspace_routes, "_CHECKPOINTER_READY", True)

    class FailingRuntime:
        def stream(self, *args, **kwargs):
            raise ProviderGenerationError(
                "Gemini generation failed (ConnectError)",
                diagnostics={
                    "provider_error_classification": "network_or_dns_failure",
                    "retryable": True,
                    "correlation_id": "corr-dns-99",
                    "failure_message": "SECRET_PROMPT_SHOULD_NOT_LEAK key=AIzaFakeSecret",
                },
            )

    monkeypatch.setattr(agent_service, "build_general_agent", lambda **kwargs: FailingRuntime())

    response = workspace_routes.stream_chat("conv-dns", ChatRequest(message="Compare recent transformer papers"), "owner-1")
    import asyncio

    async def _collect():
        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk.decode("utf-8") if isinstance(chunk, bytes) else chunk)
        return "".join(chunks)

    raw_sse = asyncio.run(_collect())

    assert "event: error" in raw_sse
    assert "event: message_complete" not in raw_sse
    assert "network_or_dns_failure" in raw_sse
    assert '"retryable":true' in raw_sse
    assert "AIzaFakeSecret" not in raw_sse
    assert "SECRET_PROMPT_SHOULD_NOT_LEAK" not in raw_sse
    assert saved_messages[-1]["status"] == "failed"
    assert finished[-1]["status"] == "failed"


@pytest.mark.skipif(
    os.getenv("GEMINI_LIVE_INTEGRATION_TEST") != "1" or not os.getenv("GEMINI_API_KEY"),
    reason="Opt-in live Gemini integration test disabled (set GEMINI_LIVE_INTEGRATION_TEST=1 and GEMINI_API_KEY).",
)
def test_live_gemini_compact_agent_decision_schema_integration():
    provider = GeminiProvider(max_retries=1, request_interval=0)
    registry = ResearchToolRegistry(
        [
            ResearchTool(
                "web_search",
                "Search external websites",
                lambda query: {"query": query},
                parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            )
        ]
    )
    schema = build_agent_decision_schema(registry)
    res = provider.generate(
        'Respond in JSON matching AgentDecision with action="final", tool_name="", arguments_json="{}", response="ok", user_status="done".',
        response_mime_type="application/json",
        response_schema=schema,
    )
    decision = AgentDecision.model_validate_json(res.text)
    assert decision.action in ("tool", "final")
