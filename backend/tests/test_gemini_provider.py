from types import SimpleNamespace

import pytest

from research_core.exceptions import ProviderConfigurationError
from research_core.providers.llm.gemini import GeminiProvider
from research_core.schemas.comparison import CrossPaperGapReport, SinglePaperGapReport


class APIError(Exception):
    status_code = 503


class FakeModels:
    def __init__(self, outcomes): self.outcomes, self.calls = list(outcomes), []
    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception): raise outcome
        return outcome


class FakeClient:
    def __init__(self, outcomes): self.models = FakeModels(outcomes)


def response(text="ok", usage=None): return SimpleNamespace(text=text, usage_metadata=usage)


def test_gemini_missing_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ProviderConfigurationError): GeminiProvider()


def test_gemini_generation_usage_and_multimodal_input():
    client = FakeClient([response(usage=SimpleNamespace(prompt_token_count=4, candidates_token_count=3, total_token_count=7))])
    provider = GeminiProvider(client=client, request_interval=0, sleep=lambda _: None)
    result = provider.generate(["prompt", b"pdf"], response_mime_type="application/json")
    assert result.text == "ok" and result.usage["input_tokens"] == 4
    assert client.models.calls[0]["contents"] == ["prompt", b"pdf"]


def test_gemini_passes_structured_response_schema():
    client = FakeClient([response()])
    provider = GeminiProvider(client=client, request_interval=0, sleep=lambda _: None)
    schema = {"type": "object", "required": ["field"]}
    provider.generate("schema prompt", response_mime_type="application/json", response_schema=schema)
    assert client.models.calls[0]["config"]["response_json_schema"] == schema


def test_installed_google_genai_sdk_converts_research_report_schemas():
    from google.genai import _transformers

    for schema in (SinglePaperGapReport, CrossPaperGapReport):
        converted = _transformers.t_schema(None, schema)
        assert converted is not None
        assert converted.type == "OBJECT"


def test_gemini_fallback_model():
    client = FakeClient([RuntimeError("bad model"), response()])
    provider = GeminiProvider(client=client, model="primary", fallback_model="fallback", request_interval=0, sleep=lambda _: None)
    result = provider.generate("x")
    assert result.model == "fallback"


def test_gemini_failure_diagnostics_are_safe_and_chained():
    failure = APIError("bad request")
    failure.status_code = 400
    client = FakeClient([failure])
    provider = GeminiProvider(client=client, model="primary", fallback_model="", request_interval=0, sleep=lambda _: None)
    from research_core.exceptions import ProviderGenerationError
    with pytest.raises(ProviderGenerationError) as caught:
        provider.generate("prompt")
    assert caught.value.__cause__ is failure
    assert caught.value.diagnostics["selected_model"] == "primary"
    assert caught.value.diagnostics["http_status"] == 400
    assert caught.value.diagnostics["provider_error_classification"] == "invalid_model_request"
    assert caught.value.diagnostics["retryable"] is False
    assert caught.value.diagnostics["correlation_id"]


def test_gemini_retries_retryable_and_detects_daily_quota():
    client = FakeClient([APIError("temporary"), response()])
    provider = GeminiProvider(client=client, max_retries=2, fallback_model="", request_interval=0, sleep=lambda _: None)
    assert provider.generate("x").text == "ok"
    assert len(client.models.calls) == 2
    quota = FakeClient([RuntimeError("daily quota exceeded")])
    provider = GeminiProvider(client=quota, max_retries=3, fallback_model="", request_interval=0, sleep=lambda _: None)
    with pytest.raises(Exception): provider.generate("x")
    assert len(quota.models.calls) == 1


def test_developer_api_removes_only_truthy_additional_properties():
    client = FakeClient([response()])
    provider = GeminiProvider(client=client, request_interval=0, sleep=lambda _: None)
    schema = {
        "type": "object",
        "properties": {
            "metadata": {"type": "object", "additionalProperties": True},
            "closed": {"type": "object", "additionalProperties": False},
        },
        "$defs": {"item": {"type": "object", "additionalProperties": {"type": "string"}}},
    }
    provider.generate("prompt", response_mime_type="application/json", response_schema=schema)
    sent = client.models.calls[0]["config"]["response_json_schema"]
    assert "additionalProperties" not in sent["properties"]["metadata"]
    assert sent["properties"]["closed"]["additionalProperties"] is False
    assert "additionalProperties" not in sent["$defs"]["item"]


def test_agent_platform_preserves_additional_properties():
    client = FakeClient([response()])
    provider = GeminiProvider(client=client, api_mode="agent_platform", request_interval=0, sleep=lambda _: None)
    schema = {"type": "object", "additionalProperties": {"type": "string"}}
    provider.generate("prompt", response_mime_type="application/json", response_schema=schema)
    assert client.models.calls[0]["config"]["response_json_schema"] == schema
