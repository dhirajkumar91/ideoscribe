"""Written, cited answers for the research chat (streamed from the papers a question found)."""

from __future__ import annotations

import asyncio
import json
import time

import pytest
from fastapi import HTTPException

import usage_tracking
from api.routes import search as search_route
from api.schemas.search import AnswerRequest
from conversation.answer_writer import (
    FOLLOW_UP_MARKER,
    Answer,
    build_answer_prompt,
    build_sources,
    cited_sources,
    split_answer,
    stream_answer,
)


def _paper(n, **extra):
    return {
        "document_id": f"doc-{n}",
        "title": f"Paper {n}",
        "published_date": "2022-03-01",
        "source_name": "arXiv",
        "abstract": f"Abstract of paper {n}. " * 5,
        "relevant_passages": [{"page_number": 3, "blocks": [{"text": f"Passage of paper {n}."}]}],
        **extra,
    }


PAPERS = [_paper(n) for n in range(1, 9)]


def _run(stream, **kwargs):
    sources = build_sources(PAPERS)
    items = list(stream_answer("prompt", sources, stream=stream, **kwargs))
    return "".join(i for i in items if isinstance(i, str)), items[-1]


# ------------------------------------------------------------------ sources and prompt

def test_sources_are_numbered_in_card_order_and_capped():
    sources = build_sources(PAPERS)
    assert [s.number for s in sources] == [1, 2, 3, 4, 5, 6]
    assert sources[0].document_id == "doc-1" and sources[0].year == "2022"
    assert "Passage (p. 3): Passage of paper 1." in sources[0].text


def test_the_prompt_holds_the_sources_the_conversation_and_the_grounding_rules():
    prompt = build_answer_prompt(
        message="which uses CNNs?",
        searched_for="machine learning",
        filters={"year_from": 2021},
        sources=build_sources(PAPERS[:2]),
        history=[{"message": "machine learning", "answer": "Earlier answer [1]."}],
    )
    assert "[1] Paper 1 (2022, arXiv)" in prompt and "[2] Paper 2" in prompt
    assert "Use ONLY the numbered sources" in prompt
    assert "User: machine learning\nAssistant: Earlier answer [1]." in prompt
    assert "{'year_from': 2021}" in prompt
    assert prompt.rstrip().endswith("User's latest message: which uses CNNs?\n\nAnswer:")


def test_follow_ups_are_asked_to_be_specific_and_answerable_from_the_papers():
    prompt = build_answer_prompt(message="q", searched_for="q", filters=None, sources=build_sources(PAPERS[:2]))
    assert f"write the line {FOLLOW_UP_MARKER}" in prompt
    # Specific: name the papers by number and something concrete from them.
    assert '"paper 2"' in prompt and "Never a vague question" in prompt
    # Useful: a comparison, a detail needed to reuse the work, and limitations.
    assert "compares two or more papers" in prompt and "limitations" in prompt
    # Answerable: only these papers.
    assert "papers or topics not listed" in prompt


# ------------------------------------------------------------------ parsing

def test_follow_ups_are_split_off_and_cleaned():
    text, follow_ups = split_answer(f"The answer [1].\n{FOLLOW_UP_MARKER}\n1. First question?\n- Second question?\n\n* Third question?\nFourth?")
    assert text == "The answer [1]."
    assert follow_ups == ["First question?", "Second question?", "Third question?"]


def test_only_real_cited_sources_are_listed():
    sources = build_sources(PAPERS)
    cited = cited_sources("A [2]. B [1, 3]. C [4-5]. D [9]. E [1].", sources)
    assert [c["number"] for c in cited] == [1, 2, 3, 4, 5]
    assert cited[1] == {"number": 2, "document_id": "doc-2", "title": "Paper 2"}


# ------------------------------------------------------------------ streaming

def test_the_marker_never_reaches_the_browser_even_when_split_across_chunks():
    raw = f"Deep learning helps [1]. It also [2].\n{FOLLOW_UP_MARKER}\nWhat next?\nWhy so?"
    chunks = [raw[i:i + 3] for i in range(0, len(raw), 3)]
    shown, answer = _run(lambda prompt: iter(chunks))
    assert "<<" not in shown and "FOLLOW" not in shown
    assert shown.strip() == answer.text == "Deep learning helps [1]. It also [2]."
    assert answer.follow_ups == ["What next?", "Why so?"]
    assert [c["number"] for c in answer.citations] == [1, 2]
    assert answer.status == "done"


def test_a_provider_failure_before_any_text_is_an_error():
    def broken(prompt):
        raise RuntimeError("all providers down")
        yield  # pragma: no cover

    with pytest.raises(RuntimeError):
        _run(broken)


def test_a_failure_midway_keeps_what_was_written():
    def flaky(prompt):
        yield "Partial answer [1]"
        raise RuntimeError("connection lost")

    shown, answer = _run(flaky)
    assert answer.status == "truncated"
    assert answer.text == "Partial answer [1] …"


def test_a_slow_answer_stops_at_the_deadline():
    def slow(prompt):
        yield "Started [1]."
        time.sleep(3)
        yield " Too late."

    started = time.monotonic()
    _shown, answer = _run(slow, deadline_seconds=0.4)
    assert time.monotonic() - started < 2
    assert answer.status == "truncated" and "Too late" not in answer.text


def test_no_first_word_in_time_is_an_error():
    def silent(prompt):
        time.sleep(3)
        yield "late"

    with pytest.raises(TimeoutError):
        _run(silent, first_token_seconds=0.3)


def test_usage_is_labelled_and_runs_in_the_callers_context():
    seen = {}

    def stream(prompt):
        seen["step"] = usage_tracking._step.get()
        seen["action"] = usage_tracking._action.get()
        yield "Answer [1]."

    token = usage_tracking._action.set({"id": "request-1", "name": "answer"})
    try:
        from contextvars import copy_context

        ctx = copy_context()
    finally:
        usage_tracking._action.reset(token)
    list(stream_answer("p", build_sources(PAPERS), stream=stream, context=ctx, step="chat_answer"))
    assert seen == {"step": "chat_answer", "action": {"id": "request-1", "name": "answer"}}


# ------------------------------------------------------------------ endpoint

async def _collect(body):
    return "".join([chunk if isinstance(chunk, str) else chunk.decode() async for chunk in body])


def _events(response):
    text = asyncio.run(_collect(response.body_iterator))
    out = []
    for block in text.strip().split("\n\n"):
        event, data = block.split("\n", 1)
        out.append((event.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return out


@pytest.fixture
def saved_question(monkeypatch):
    saved = {}
    entry = {"id": "e2", "session_id": "s1", "query": "which ones use CNNs?",
             "snapshot": {"query": "machine learning cnn", "results": PAPERS[:3],
                          "interpretation": {"query": "machine learning cnn", "filters": {}}}}
    monkeypatch.setattr(search_route, "get_entry", lambda owner, entry_id: entry if (owner, entry_id) == ("u1", "e2") else None)
    monkeypatch.setattr(search_route, "check_daily_ai_limit", lambda: None)
    monkeypatch.setattr(search_route, "recent_turns", lambda owner, session, limit: [
        {"id": "e1", "message": "machine learning", "answer": "First answer [1]."},
        {"id": "e2", "message": "which ones use CNNs?", "answer": None},
    ])
    monkeypatch.setattr(search_route, "attach_answer", lambda owner, entry_id, answer: saved.update({entry_id: answer}) or True)
    return saved


def test_the_answer_streams_then_is_saved(saved_question, monkeypatch):
    prompts = []

    def fake_stream(prompt, sources, **kwargs):
        prompts.append(prompt)
        yield "CNNs appear in "
        yield "[2]."
        yield Answer(text="CNNs appear in [2].", follow_ups=["Which dataset?"], citations=[{"number": 2}])

    monkeypatch.setattr(search_route, "stream_answer", fake_stream)
    events = _events(search_route.answer_endpoint(AnswerRequest(entry_id="e2"), client_id="u1"))
    assert [e for e, _ in events] == ["token", "token", "done"]
    assert events[-1][1]["answer"]["text"] == "CNNs appear in [2]."
    assert saved_question["e2"]["follow_ups"] == ["Which dataset?"]
    # Only the turns before this question are given as conversation.
    assert "Assistant: First answer [1]." in prompts[0] and "User: which ones use CNNs?\n" not in prompts[0]
    assert "User's latest message: which ones use CNNs?" in prompts[0]


def test_a_failed_answer_reports_an_error_and_saves_nothing(saved_question, monkeypatch):
    def broken(prompt, sources, **kwargs):
        raise RuntimeError("down")
        yield  # pragma: no cover

    monkeypatch.setattr(search_route, "stream_answer", broken)
    events = _events(search_route.answer_endpoint(AnswerRequest(entry_id="e2"), client_id="u1"))
    assert [e for e, _ in events] == ["error"]
    assert saved_question == {}


@pytest.mark.parametrize(("client_id", "entry_id", "status"), [(None, "e2", 401), ("u2", "e2", 404), ("u1", "nope", 404)])
def test_only_the_owner_can_get_an_answer(saved_question, client_id, entry_id, status):
    with pytest.raises(HTTPException) as caught:
        search_route.answer_endpoint(AnswerRequest(entry_id=entry_id), client_id=client_id)
    assert caught.value.status_code == status


def test_the_daily_allowance_is_respected(saved_question, monkeypatch):
    def limit():
        raise HTTPException(status_code=429, detail="Today's AI allowance is used up.")

    monkeypatch.setattr(search_route, "check_daily_ai_limit", limit)
    with pytest.raises(HTTPException) as caught:
        search_route.answer_endpoint(AnswerRequest(entry_id="e2"), client_id="u1")
    assert caught.value.status_code == 429


# ------------------------------------------------------------------ papers shown earlier

def test_sources_keep_the_card_numbers_they_were_shown_with():
    papers = [_paper(2, card_number=2), _paper(5, card_number=5)]
    sources = build_sources(papers)
    assert [s.number for s in sources] == [2, 5]
    # Citations of numbers that are not among these papers are ignored.
    assert [c["number"] for c in cited_sources("Both [2] and [5] agree, unlike [1].", sources)] == [2, 5]


def test_an_answer_about_shown_papers_uses_all_of_them_and_says_so(saved_question, monkeypatch):
    entry = {"id": "e3", "session_id": "s1", "query": "compare #2 and #8",
             "snapshot": {"query": "machine learning", "results": [_paper(n, card_number=n) for n in range(1, 9)],
                          "interpretation": {"kind": "papers", "query": "machine learning", "filters": {}, "papers": []}}}
    monkeypatch.setattr(search_route, "get_entry", lambda owner, entry_id: entry)
    prompts = []

    def fake_stream(prompt, sources, **kwargs):
        prompts.append((prompt, [s.number for s in sources]))
        yield Answer(text="They differ [2], [8].", follow_ups=[], citations=[])

    monkeypatch.setattr(search_route, "stream_answer", fake_stream)
    _events(search_route.answer_endpoint(AnswerRequest(entry_id="e3"), client_id="u1"))
    prompt, numbers = prompts[0]
    assert numbers == list(range(1, 9))  # more than the usual six: every paper asked about
    assert "papers shown earlier in this conversation" in prompt
    assert "[8]" in prompt
