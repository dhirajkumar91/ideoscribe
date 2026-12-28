"""Regression tests for Stage 2 Research Gap Analysis routing, budgeting, structured output & retries."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi import HTTPException

from api.services import quick_tools
from research_core.exceptions import AnalysisParsingError
from research_core.prompts.cross_paper_analysis import CROSS_PAPER_PROMPT_TEMPLATE
from research_core.providers.llm.base import LLMResponse
from research_core.providers.llm.capabilities import get_gateway_model_capability
from research_core.providers.llm.errors import ClassifiedProviderError
from research_core.providers.llm.model_router import RoleBasedModelRouter
from research_core.providers.llm.openai_compat import OpenAICompatibleProvider
from research_core.providers.llm.registry import ProviderRegistry
from research_core.providers.llm.routed_provider import RoutedLLMProvider
from research_core.schemas.comparison import CrossPaperGapReport
from research_core.services.gap_analysis import GapAnalysisService


def _paper(title: str, aid: str) -> dict[str, Any]:
    return {
        "metadata": {"analysis_id": aid},
        "document_name": f"{title}.pdf",
        "analysis": {
            "paper_title": title,
            "research_objectives": ["Improve ASR"],
            "problem_statement": "ASR struggles on dysarthric speech.",
            "methodology": ["Cross-speaker training"],
            "algorithms": ["Transformer"],
            "datasets": ["TORGO"],
            "evaluation_metrics": ["WER"],
            "major_findings": ["WER improved 4%"],
            "limitations": ["Small dataset"],
            "unanswered_questions": ["Cross-lingual transfer"],
            "future_research_directions": ["Multilingual corpora"],
            "supporting_evidence": ["Page 3, results"],
        },
    }


def _valid_cross_gap_report() -> dict[str, Any]:
    return {
        "research_domain": "speech recognition",
        "configuration_applied": {
            "gap_discovery": {"enabled": True, "dimensions": ["dataset", "evaluation"], "selection_mode": "custom"},
            "multi_dimensional_investigation": {"enabled": True, "strategy": "automatic", "combinations": []},
            "minimum_gap_target": 2,
        },
        "cross_paper_comparison": {
            "common_research_areas": ["Dysarthric ASR"],
            "methodological_comparison": ["Both evaluate on TORGO"],
            "contradictory_findings": [],
        },
        "dimension_wise_analysis": [
            {
                "dimension": "dataset",
                "dimension_label": "Dataset / Data",
                "coverage_summary": "Only TORGO used.",
                "status": "gaps_found",
                "gaps": [],
            }
        ],
        "potential_research_gaps": [
            {
                "gap_id": "GAP-01",
                "gap_title": "Single-corpus evaluation",
                "primary_dimension": "dataset",
                "related_dimensions": ["evaluation"],
                "gap_description": "Papers rely solely on TORGO.",
                "why_it_matters": "Limits generalization.",
                "gap_origin": "cross_paper_inference",
                "supporting_papers": ["Paper A.pdf", "Paper B.pdf"],
                "evidence": [{"paper": "Paper A.pdf", "observation": "Uses TORGO only", "page_or_section": "Page 3"}],
                "confidence": "medium",
                "confidence_reason": "Two papers show the same limitation.",
            }
        ],
        "multi_dimensional_gaps": [
            {
                "gap_id": "MDG-01",
                "gap_title": "Dataset size impacts evaluation validity",
                "dimensions_involved": ["dataset", "evaluation"],
                "relationship_observed": "Small speaker pools increase WER variance.",
                "gap_description": "Small cohorts prevent robust cross-speaker benchmarking.",
                "supporting_papers": ["Paper A.pdf"],
                "evidence": [{"paper": "Paper A.pdf", "observation": "Small cohort", "page_or_section": "Page 4"}],
                "gap_origin": "cross_paper_inference",
                "confidence": "low",
                "causality_status": "association_only",
            }
        ],
        "proposed_research_opportunities": [],
        "gap_count_summary": {
            "requested_minimum": 2,
            "identified_distinct_gaps": 1,
            "target_met": False,
            "explanation_if_below_target": "Only one well-supported gap.",
        },
        "novelty_verification_needed": ["Verify across wider dysarthria literature"],
        "overall_conclusion": "Dataset diversity is a primary bottleneck.",
    }


# 1 & 2: Service-specific roles and preserved model overrides
def test_quick_tools_assigns_dedicated_roles_and_preserves_override(monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("RESEARCH_REPOSITORY_BACKEND", "json")
    monkeypatch.setenv("RESEARCH_JSON_STORAGE_DIR", str(tmp_path / "repo"))

    _repo, paper_svc, gap_svc, comp_svc, _wf = quick_tools._services()
    assert paper_svc.provider.role == "paper_analyst"
    assert gap_svc.provider.role == "gap_researcher"
    assert comp_svc.provider.role == "cross_paper_analyst"
    assert gap_svc.provider.max_output_tokens > paper_svc.provider.max_output_tokens

    _r2, p2, g2, c2, _wf2 = quick_tools._services(model_override="gemini-3.8-flash")
    assert p2.provider.model == "gemini-3.8-flash"
    assert g2.provider is p2.provider
    assert c2.provider is p2.provider


# 3 & 4: Explicit output-token budgeting & model-specific output-limit enforcement
def test_gap_service_explicit_output_budget_respects_model_cap():
    captured_budgets: list[int] = []

    class _CappedProvider:
        role = "gap_researcher"
        model = "capped-model"
        max_output_tokens = 6000

        def max_output_budget(self, **_kw):
            return 6000

        def generate(self, prompt, *, max_output_tokens=None, **_kw):
            captured_budgets.append(max_output_tokens)
            return LLMResponse(json.dumps(_valid_cross_gap_report()), "capped-model", "test")

    svc = GapAnalysisService(_CappedProvider())
    res = svc.analyze([_paper("A", "id-1"), _paper("B", "id-2"), _paper("C", "id-3"), _paper("D", "id-4")])
    assert res.report.model_dump()["research_domain"] == "speech recognition"
    assert captured_budgets == [6000]  # capped below base 4-paper request of 11264


# 5: Truncated JSON response triggers increased output budget & concise retry
def test_gap_service_retries_truncated_json_with_higher_output_budget():
    calls: list[dict[str, Any]] = []

    class _TruncateOnceProvider:
        role = "gap_researcher"
        model = "large-cap"

        def max_output_budget(self, **_kw):
            return 16384

        def generate(self, prompt, *, max_output_tokens=None, **_kw):
            calls.append({"prompt": prompt, "max_output_tokens": max_output_tokens})
            if len(calls) == 1:
                return LLMResponse('{"research_domain": "speech", "potential_research_gaps": [', "large-cap", "sambanova")
            assert "PREVIOUS OUTPUT TRUNCATED" in prompt
            return LLMResponse(json.dumps(_valid_cross_gap_report()), "large-cap", "sambanova")

    svc = GapAnalysisService(_TruncateOnceProvider())
    svc.analyze([_paper("A", "id-1"), _paper("B", "id-2")])
    assert len(calls) == 2
    assert calls[1]["max_output_tokens"] > calls[0]["max_output_tokens"]
    assert calls[1]["max_output_tokens"] <= 16384


# 6 & 7: Invalid enum and invalid nested evidence structure trigger precise corrective retry
def test_gap_service_corrects_invalid_enum_and_nested_evidence():
    bad = _valid_cross_gap_report()
    bad["multi_dimensional_gaps"][0]["gap_origin"] = "author_stated_limitation"  # disallowed in MultiDimensionalGap
    bad["multi_dimensional_gaps"][0]["evidence"] = ["plain string instead of object"]
    prompts: list[str] = []

    class _EnumRetryProvider:
        role = "gap_researcher"
        model = "m"

        def generate(self, prompt, **_kw):
            prompts.append(prompt)
            if len(prompts) == 1:
                return LLMResponse(json.dumps(bad), "m", "groq")
            assert "multi_dimensional_gaps.0.gap_origin" in prompt
            assert "multi_dimensional_gaps.0.evidence" in prompt
            return LLMResponse(json.dumps(_valid_cross_gap_report()), "m", "groq")

    res = GapAnalysisService(_EnumRetryProvider()).analyze([_paper("A", "id-1"), _paper("B", "id-2")])
    assert len(prompts) == 2
    assert res.report.model_dump()["multi_dimensional_gaps"][0]["gap_origin"] == "cross_paper_inference"


# 8: OpenAI-compatible structured-output passes json_schema where supported and falls back to json_object
def test_openai_compat_json_schema_support_and_fallback():
    assert get_gateway_model_capability("groq", "openai/gpt-oss-120b").supports_json_schema is True
    assert get_gateway_model_capability("sambanova", "gpt-oss-120b").supports_json_schema is False

    seen_formats: list[dict[str, Any]] = []

    class _GroqProv(OpenAICompatibleProvider):
        provider_name = "groq"

    def _handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode())
        seen_formats.append(body.get("response_format"))
        if len(seen_formats) == 1:
            return httpx.Response(400, json={"error": {"message": "json_schema not supported"}})
        return httpx.Response(200, json={"model": "openai/gpt-oss-120b", "choices": [{"message": {"content": "{}"}}]})

    prov = _GroqProv(
        api_key="gsk_test",
        base_url="https://api.groq.com/openai/v1",
        model="openai/gpt-oss-120b",
        http_client=httpx.Client(transport=httpx.MockTransport(_handler)),
    )
    resp = prov.generate("Return JSON", response_mime_type="application/json", response_schema=CrossPaperGapReport)
    assert resp.text == "{}"
    assert seen_formats[0]["type"] == "json_schema"
    assert seen_formats[1] == {"type": "json_object"}


# 9: Groq TPM rate-limit failover using role=gap_researcher
def test_gap_researcher_fails_over_immediately_on_groq_tpm(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_gap_tpm")
    monkeypatch.setenv("SAMBANOVA_API_KEY", "sn_test_gap_tpm")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    calls: list[tuple[str, str]] = []

    class _FakeProv:
        def __init__(self, pname: str, model: str):
            self.provider_name = pname
            self.model = model

        def generate(self, _prompt, *, model=None, **_kw):
            calls.append((self.provider_name, model or self.model))
            if self.provider_name == "groq":
                raise ClassifiedProviderError(
                    "TPM exceeded",
                    category="rate_limited",
                    limit_scope="tpm",
                    provider="groq",
                    model=model or self.model,
                    http_status=429,
                    retryable=True,
                )
            return LLMResponse(json.dumps(_valid_cross_gap_report()), model or self.model, "sambanova")

    reg = ProviderRegistry()
    monkeypatch.setattr(reg, "create_provider", lambda pname, model=None, **_kw: _FakeProv(pname, model))
    rp = RoutedLLMProvider(role="gap_researcher", requires_structured_output=True, registry=reg)
    res = GapAnalysisService(rp).analyze([_paper("A", "id-1"), _paper("B", "id-2")])
    assert calls[0][0] == "groq"
    assert ("sambanova", "gpt-oss-120b") in calls
    assert res.metadata.provider.provider == "sambanova"


# 10: Prompt matches actual ResearchGapConfig & MultiDimensionalGap.evidence schema
def test_cross_paper_prompt_matches_pydantic_schema_structure():
    assert '"gap_discovery"' in CROSS_PAPER_PROMPT_TEMPLATE
    assert '"multi_dimensional_investigation"' in CROSS_PAPER_PROMPT_TEMPLATE
    assert '"selected_dimensions": []' not in CROSS_PAPER_PROMPT_TEMPLATE
    assert '"page_or_section": ""' in CROSS_PAPER_PROMPT_TEMPLATE
    # Appears in both potential_research_gaps and multi_dimensional_gaps examples
    assert CROSS_PAPER_PROMPT_TEMPLATE.count('"page_or_section": ""') >= 2


# 11: Safe API 502 error serialization includes validation_errors without internals
def test_api_error_serialization_exposes_safe_validation_metadata():
    err = AnalysisParsingError(
        "Research-gap response did not match the required schema after a corrective retry",
        validation_errors=[
            {"field_path": "multi_dimensional_gaps.0.gap_origin", "error_type": "literal_error", "expected": "valid literal"}
        ],
        retry_attempted=True,
        error_category="schema_validation",
    )
    with pytest.raises(HTTPException) as exc:
        quick_tools._raise_http(err)
    assert exc.value.status_code == 502
    detail = exc.value.detail
    assert detail["category"] == "schema_validation"
    assert detail["retry_attempted"] is True
    assert detail["validation_errors"][0]["field_path"] == "multi_dimensional_gaps.0.gap_origin"
    assert "correlation_id" in detail
