"""Token usage tracking: counts, action grouping, and never failing a call."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks, FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

import usage_tracking
from research_core.providers.llm.gemini import GeminiProvider
from usage_tracking import (
    UsageActionMiddleware,
    record_embedding,
    record_gemini,
    record_groq,
    record_usage,
    track_action,
    track_step,
)


@pytest.fixture
def rows(monkeypatch):
    saved = []
    monkeypatch.setenv("AI_USAGE_TRACKING", "on")
    monkeypatch.setattr(usage_tracking, "_paused_until", 0.0)
    monkeypatch.setattr(usage_tracking, "_save", saved.append)
    return saved


def gemini_response(text="ok", **usage):
    return SimpleNamespace(text=text, usage_metadata=SimpleNamespace(**usage))


def record(step="step"):
    record_usage(provider="p", model="m", step=step, input_tokens=1)


def test_gemini_counts_thinking_separately(rows):
    record_gemini(
        gemini_response(prompt_token_count=10, candidates_token_count=4,
                        thoughts_token_count=6, tool_use_prompt_token_count=None),
        "gemini-x", step="chat",
    )
    assert (rows[0]["input_tokens"], rows[0]["output_tokens"],
            rows[0]["thinking_tokens"], rows[0]["total_tokens"]) == (10, 4, 6, 20)


def test_groq_reasoning_is_not_counted_twice(rows):
    record_groq({"usage": {"prompt_tokens": 100, "completion_tokens": 50,
                           "completion_tokens_details": {"reasoning_tokens": 30}}},
                "gpt-oss", step="summary")
    assert (rows[0]["output_tokens"], rows[0]["thinking_tokens"],
            rows[0]["total_tokens"]) == (20, 30, 150)


def test_embedding_uses_provider_count_or_marks_estimate(rows):
    counted = SimpleNamespace(embeddings=[
        SimpleNamespace(statistics=SimpleNamespace(token_count=7.0)),
        SimpleNamespace(statistics=SimpleNamespace(token_count=5.0)),
    ])
    record_embedding(counted, ["a", "b"], "e", step="embed_documents")
    record_embedding(SimpleNamespace(embeddings=[SimpleNamespace(statistics=None)]),
                     ["x" * 400], "e", step="embed_query")
    assert (rows[0]["total_tokens"], rows[0]["estimated"]) == (12, False)
    assert (rows[1]["total_tokens"], rows[1]["estimated"]) == (100, True)


def test_calls_in_worker_threads_share_the_action(rows):
    with track_action("search"), ThreadPoolExecutor(2) as pool:
        for future in [pool.submit(copy_context().run, record) for _ in range(3)]:
            future.result()
    record()
    assert {row["action"] for row in rows[:3]} == {"search"}
    assert len({row["action_id"] for row in rows[:3]}) == 1
    assert rows[3]["action"] == "other"


def test_track_step_overrides_the_default_label(rows):
    with track_step("session_title"):
        record("summary")
    record("summary")
    assert [row["step"] for row in rows] == ["session_title", "summary"]


def test_requests_are_named_after_their_endpoint(rows):
    app = FastAPI()
    app.add_middleware(UsageActionMiddleware)

    @app.get("/items/{item_id}")
    def search_endpoint(item_id: str, background: BackgroundTasks):
        record("one")
        background.add_task(record, "background")

    @app.get("/stream")
    def chat_stream():
        def body():
            record("stream")
            yield "x"
        return StreamingResponse(body())

    client = TestClient(app)
    client.get("/items/1")
    client.get("/items/2")
    client.get("/stream")
    assert [(row["action"], row["step"]) for row in rows] == [
        ("search", "one"), ("search", "background"),
        ("search", "one"), ("search", "background"), ("chat_stream", "stream"),
    ]
    assert rows[0]["action_id"] == rows[1]["action_id"] != rows[2]["action_id"]


def test_failure_never_reaches_the_caller_and_pauses(monkeypatch, rows):
    attempts = []

    def broken(row):
        attempts.append(row)
        raise RuntimeError("no table")

    monkeypatch.setattr(usage_tracking, "_save", broken)
    record()
    record()
    assert len(attempts) == 1


def test_off_switch(monkeypatch, rows):
    monkeypatch.setenv("AI_USAGE_TRACKING", "off")
    record()
    assert rows == []


def test_stream_is_recorded_once_even_when_the_reader_stops_early(rows):
    def stream(**_):
        yield gemini_response("a", prompt_token_count=10, candidates_token_count=1)
        yield gemini_response("b", prompt_token_count=10, candidates_token_count=2)

    client = SimpleNamespace(models=SimpleNamespace(generate_content_stream=stream))
    provider = GeminiProvider(api_key="x", model="gemini-3.8-flash", client=client,
                              request_interval=0)
    assert list(provider.generate_stream("hi")) == ["a", "b"]
    assert [row["output_tokens"] for row in rows] == [2]

    reader = provider.generate_stream("hi")
    next(reader)
    reader.close()
    assert [row["output_tokens"] for row in rows] == [2, 1]


def test_gemini_fallback_returns_the_reply_and_is_recorded(monkeypatch, rows):
    """Uses the real call path: only the Gemini client itself is fake."""
    from summarization import summarizer

    calls = []

    def generate_content(**kwargs):
        calls.append(kwargs["model"])
        return gemini_response('{"a": 1}', prompt_token_count=10, candidates_token_count=2)

    monkeypatch.setattr(summarizer, "MIN_SECONDS_BETWEEN_GENERATIONS", 0)
    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    response, model = summarizer._generate_with_model_fallback(client, ["hi"], "test")
    assert response.text == '{"a": 1}'
    assert calls == [model] == [summarizer.MODEL_NAME]
    assert [row["total_tokens"] for row in rows] == [12]
