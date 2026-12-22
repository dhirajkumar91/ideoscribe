"""Backups are called only after the main provider failed, and fail safely."""

from types import SimpleNamespace as NS

import pytest

import chat_backup
import usage_tracking
from key_pool import KeyPool
from research_core.exceptions import ProviderGenerationError
from research_core.providers.llm.gemini import reset_provider_health
from research_core.providers.llm.gemini_with_backup import GeminiWithBackupProvider
from summarization import session_titles, summarizer

USAGE = NS(prompt_tokens=10, completion_tokens=6, total_tokens=16,
           completion_tokens_details=NS(reasoning_tokens=2))


class APIError(Exception):
    def __init__(self, status_code, code=None):
        super().__init__(f"error {status_code}")
        self.status_code, self.code = status_code, code


class FakeStream(list):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def fake_backup(monkeypatch, backup, keys):
    """Fake one backup; ``answer`` is a text, a list (stream), an error, or a
    function of (key, model) returning one of these."""
    fake = NS(answer="backup answer", calls=[])

    def client(key):
        def create(**request):
            fake.calls.append({"key": key, **request})
            answer = fake.answer(key, request["model"]) if callable(fake.answer) else fake.answer
            if isinstance(answer, Exception):
                raise answer
            if request.get("stream"):
                pieces = [NS(usage=None, choices=[NS(delta=NS(content=t))]) for t in answer]
                return FakeStream(pieces + [NS(usage=USAGE, choices=[])])
            return NS(usage=USAGE, choices=[NS(message=NS(content=answer), finish_reason="stop")])

        return NS(chat=NS(completions=NS(create=create)))

    monkeypatch.setenv(f"{backup.provider.upper()}_BACKUP", "on")
    monkeypatch.setattr(backup, "_keys", keys)
    monkeypatch.setattr(backup, "_pool", KeyPool(keys))
    monkeypatch.setattr(backup, "_key_pool", lambda: backup._pool)
    monkeypatch.setattr(backup, "_client", client)
    return fake


@pytest.fixture
def openai(monkeypatch):
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    return fake_backup(monkeypatch, chat_backup.OPENAI, ["key"])


@pytest.fixture
def groq(monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "gpt-oss-big")
    monkeypatch.setenv("GROQ_FAST_MODEL", "small")
    return fake_backup(monkeypatch, chat_backup.GROQ, ["k1", "k2"])


@pytest.fixture
def rows(monkeypatch):
    saved = []
    monkeypatch.setenv("AI_USAGE_TRACKING", "on")
    monkeypatch.setattr(usage_tracking, "_paused_until", 0.0)
    monkeypatch.setattr(usage_tracking, "_save", saved.append)
    return saved


def provider(outcome, **options):
    """Provider whose Gemini call raises ``outcome`` or returns / streams it."""
    def generate_content(**_):
        if isinstance(outcome, Exception):
            raise outcome
        return NS(text=outcome, usage_metadata=None)

    def generate_content_stream(**_):
        if isinstance(outcome, Exception):
            raise outcome
        for item in outcome:
            if isinstance(item, Exception):
                raise item
            yield NS(text=item, usage_metadata=None)

    reset_provider_health()
    client = NS(models=NS(generate_content=generate_content,
                          generate_content_stream=generate_content_stream))
    return GeminiWithBackupProvider(client=client, max_retries=1, request_interval=0,
                                    fallback_model="", **options)


def test_openai_is_not_called_when_gemini_works(openai):
    assert provider("gemini answer").generate("hi").provider == "gemini"
    assert list(provider(["a", "b"]).generate_stream("hi")) == ["a", "b"]
    assert openai.calls == []


@pytest.mark.parametrize("status", [401, 429, 503])
def test_openai_answers_when_gemini_fails(openai, rows, status):
    openai.answer = '{"ok": true}'
    result = provider(APIError(status), system_instruction="Be brief.").generate(
        "hi", response_mime_type="application/json",
        response_schema={"type": "object", "required": ["ok"]},
    )
    assert (result.text, result.provider, result.model) == ('{"ok": true}', "openai", "gpt-6-luna")
    request = openai.calls[0]
    assert request["response_format"] == {"type": "json_object"}
    system = request["messages"][0]["content"]
    assert "Be brief." in system and '"required":["ok"]' in system
    assert (rows[0]["provider"], rows[0]["input_tokens"], rows[0]["output_tokens"],
            rows[0]["thinking_tokens"]) == ("openai", 10, 4, 2)


def test_streaming_backup(openai, rows):
    openai.answer = ["Hel", "lo"]
    chat = provider(APIError(503), lane="fast_chat")
    assert list(chat.generate_stream("hi")) == ["Hel", "lo"]
    assert openai.calls[0]["reasoning_effort"] == "none"
    assert len(rows) == 1 and not rows[0]["estimated"]


def test_stopping_the_stream_early_records_an_estimate(openai, rows):
    openai.answer = ["Hello there", "more"]
    stream = provider(APIError(503)).generate_stream("a question")
    next(stream)
    stream.close()
    assert len(rows) == 1 and rows[0]["estimated"]


def test_half_finished_answer_is_not_continued_by_openai(openai):
    stream = provider(["partial", APIError(503)]).generate_stream("hi")
    assert next(stream) == "partial"
    with pytest.raises(ProviderGenerationError):
        next(stream)
    assert openai.calls == []


def test_pdf_prompts_and_bad_requests_stay_on_gemini(openai):
    with pytest.raises(ProviderGenerationError):
        provider(APIError(503)).generate(["prompt", b"pdf"])
    with pytest.raises(ProviderGenerationError):
        provider(APIError(400)).generate("hi")
    assert openai.calls == []


def test_no_credits_keeps_gemini_error_and_pauses_the_backup(openai):
    openai.answer = APIError(429, "credit_balance_exhausted")
    for _ in range(2):
        with pytest.raises(ProviderGenerationError, match="Gemini"):
            provider(APIError(503)).generate("hi")
        with pytest.raises(ProviderGenerationError, match="Gemini"):
            list(provider(APIError(503)).generate_stream("hi"))
    assert len(openai.calls) == 1


def test_needs_a_key_and_can_be_turned_off(monkeypatch):
    backup = chat_backup.ChatBackup("openai", model_settings=[], timeout=1)
    monkeypatch.setenv("OPENAI_BACKUP", "on")
    monkeypatch.setattr(chat_backup, "env_keys", lambda _name: [])
    assert not backup.is_available()
    monkeypatch.setattr(chat_backup, "env_keys", lambda _name: ["key"])
    assert backup.is_available()
    monkeypatch.setenv("OPENAI_BACKUP", "off")
    assert not backup.is_available()


def test_groq_answers_before_openai(groq, openai, rows):
    result = provider(APIError(503), lane="fast_chat").generate("hi")
    assert (result.provider, result.model) == ("groq", "gpt-oss-big")
    assert groq.calls[0]["reasoning_effort"] == "low"
    assert rows[0]["provider"] == "groq"
    groq.answer = ["a", "b"]
    assert list(provider(APIError(503)).generate_stream("hi")) == ["a", "b"]
    assert openai.calls == []


def test_groq_rate_limit_tries_other_model_then_other_key(groq, openai):
    groq.answer = lambda key, _model: APIError(429) if key == "k1" else "from k2"
    assert provider(APIError(503)).generate("hi").text == "from k2"
    assert [(c["key"], c["model"]) for c in groq.calls] == [
        ("k1", "gpt-oss-big"), ("k1", "small"), ("k2", "gpt-oss-big")]
    assert "reasoning_effort" not in groq.calls[1]


@pytest.mark.parametrize("error, tries", [(APIError(429), 4), (APIError(413), 1), (TimeoutError(), 1)])
def test_openai_answers_when_groq_fails(groq, openai, error, tries):
    groq.answer = error
    openai.answer = ["ok"]
    assert list(provider(APIError(503)).generate_stream("hi")) == ["ok"]
    assert len(groq.calls) == tries


def test_half_finished_groq_answer_is_not_restarted(monkeypatch, groq, openai):
    def broken(*_):
        yield "partial"
        raise APIError(429)

    monkeypatch.setattr(chat_backup.GROQ, "_stream_once", broken)
    stream = provider(APIError(503)).generate_stream("hi")
    assert next(stream) == "partial"
    with pytest.raises(ProviderGenerationError):
        next(stream)
    assert openai.calls == []


def test_title_and_summary_use_openai_last(monkeypatch, openai):
    monkeypatch.setattr(summarizer, "GROQ_API_KEY", None)
    monkeypatch.setattr(summarizer, "API_KEY", None)
    openai.answer = '{"title": "Solar Cell Efficiency"}'
    assert session_titles.generate_session_title("solar cells?") == "Solar Cell Efficiency"

    monkeypatch.setattr(summarizer, "_build_prompt", lambda *_: "Return JSON")
    monkeypatch.setattr(summarizer, "_clean_model_output", lambda data, _sources: data)
    openai.answer = '{"executive_synthesis": "x"}'
    assert summarizer._generate_summary("q", [{}, {}], {}) == (
        {"executive_synthesis": "x"}, summarizer.STATUS_GENERATED, "gpt-6-luna")
