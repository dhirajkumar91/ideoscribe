"""When Gemini's daily quota runs out, later calls go straight to the backups,
and a backup's loosely formatted answer still yields usable solution designs."""

import json
from types import SimpleNamespace as NS

import pytest

import chat_backup
from research_core.exceptions import AnalysisParsingError
from research_core.providers.llm.gemini import (
    GeminiProvider,
    get_provider_health_snapshot,
    reset_provider_health,
)
from research_core.providers.llm.gemini_with_backup import GeminiWithBackupProvider
from research_core.schemas.lifecycle import HypothesisData
from research_core.services.solution_design.service import SolutionDesignService
from tests.test_chat_backup import fake_backup

QUOTA_TEXT = (
    "429 RESOURCE_EXHAUSTED. Quota exceeded for metric: generate_content_free_tier_requests, "
    "description: Generate content requests per day limit exceeded on Free Tier. "
    "quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier. Please retry in 19h51m48.4s."
)


class QuotaError(Exception):
    status_code = 429

    def __init__(self, text=QUOTA_TEXT):
        super().__init__(text)


@pytest.fixture
def groq(monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "gpt-oss-big")
    monkeypatch.setenv("GROQ_FAST_MODEL", "small")
    monkeypatch.setattr(chat_backup.OPENAI, "is_available", lambda: False)
    return fake_backup(monkeypatch, chat_backup.GROQ, ["k1"])


def quota_provider():
    calls = []

    def generate_content(**request):
        calls.append(request["model"])
        raise QuotaError()

    reset_provider_health()
    client = NS(models=NS(generate_content=generate_content, generate_content_stream=generate_content))
    provider = GeminiWithBackupProvider(
        client=client, model="gemini-test", max_retries=1, request_interval=0, fallback_model=""
    )
    return provider, calls


@pytest.mark.parametrize(
    "text, seconds",
    [
        ("retryDelay': '71508s'", 71508),
        ("Please retry in 19h51m48.4s.", 19 * 3600 + 51 * 60 + 48.4),
        ("Please retry in 30s.", 60),  # never shorter than a minute
        ("retryDelay': '999999s'", 86400),  # never longer than a day
        ("no hint at all", 3600),
    ],
)
def test_quota_reset_time_is_read_from_the_error(monkeypatch, text, seconds):
    monkeypatch.delenv("GEMINI_QUOTA_COOLDOWN_SECONDS", raising=False)
    assert GeminiProvider._quota_reset_seconds(Exception(text)) == pytest.approx(seconds)


def test_used_up_quota_skips_gemini_until_reset(groq):
    provider, gemini_calls = quota_provider()
    try:
        first = provider.generate("hi")
        assert (first.provider, first.text) == ("groq", "backup answer")
        assert gemini_calls == ["gemini-test"]

        # The circuit opened on the first failure, for about the reset time.
        health = get_provider_health_snapshot()
        entry = next(value for key, value in health.items() if "gemini-test" in key)
        assert entry["state"] == "open"
        assert entry["cooldown_remaining_s"] > 19 * 3600

        # The next call does not spend time on Gemini at all.
        second = provider.generate("again")
        assert second.provider == "groq"
        assert gemini_calls == ["gemini-test"]
        assert len(groq.calls) == 2
    finally:
        reset_provider_health()


class FakeLLM:
    def __init__(self, text):
        self.text = text

    def generate(self, *_args, **_kwargs):
        return NS(text=self.text)


def hypothesis():
    return HypothesisData(
        id="hyp-1", project_id="proj-1", owner_id="owner-1", source_gap_id="gap-1",
        title="H1", problem_statement="Lexical shortcuts", hypothesis_statement="S",
        expected_outcome="Lower WER", status="approved",
    )


def test_loosely_formatted_backup_answer_still_gives_solutions():
    answer = json.dumps({"candidates": [
        {
            "title": "Hybrid acoustic model",
            "model_strategy": "Hybrid Architecture",
            "proposed_approach": "Combine a CNN front end with a pretrained encoder.",
            "technical_reasoning": {"why": "keeps acoustic detail"},
            "implementation_complexity": "Moderate",
            "limitations": "Needs 16 kHz audio; small cohort",
            "expected_advantages": [{"point": "robust"}],
            "computational_requirements": "1 GPU",
        },
        {"title": "From scratch", "model_strategy": "custom", "technical_reasoning": "Full control."},
        # Dropped: pretrained without the required justification.
        {"title": "Fine-tune", "model_strategy": "fine-tuning", "proposed_approach": "Fine-tune."},
    ]})
    results = SolutionDesignService(FakeLLM(answer)).generate_solutions(hypothesis())

    assert [r.model_strategy for r in results] == ["hybrid_architecture", "custom_from_scratch"]
    first, second = results
    assert first.implementation_complexity == "medium"
    assert first.limitations == ["Needs 16 kHz audio", "small cohort"]
    assert first.technical_reasoning == "why: keeps acoustic detail"
    assert first.expected_advantages == ["point: robust"]
    assert second.proposed_approach == "Full control."
    assert second.limitations == ["Requires empirical validation"]


def test_no_usable_candidate_is_a_parsing_error():
    answer = json.dumps([{"title": "Fine-tune", "model_strategy": "pretrained_adaptation"}])
    with pytest.raises(AnalysisParsingError, match="None of the generated solution designs"):
        SolutionDesignService(FakeLLM(answer)).generate_solutions(hypothesis())
    with pytest.raises(AnalysisParsingError, match="no candidates"):
        SolutionDesignService(FakeLLM('{"solutions": []}')).generate_solutions(hypothesis())
