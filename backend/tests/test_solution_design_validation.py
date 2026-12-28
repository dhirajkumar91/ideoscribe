"""Regression tests for Stage 2 solution-design validation, error observability, and pretrained justification."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.routes import gap_development as gd_routes
from main import app
from research_core.exceptions import AnalysisParsingError, ResearchInputValidationError
from research_core.providers.llm.base import LLMResponse
from research_core.schemas.lifecycle import HypothesisData
from research_core.services.solution_design.service import SolutionDesignService


def _hypothesis() -> HypothesisData:
    return HypothesisData(
        id="hyp-1",
        project_id="proj-1",
        owner_id="owner-1",
        source_gap_id="gap-1",
        title="Sparse attention improves severe dysarthric ASR",
        problem_statement="ASR degrades sharply on severe dysarthric speech.",
        hypothesis_statement="Learnable scattering + sparse attention reduces WER.",
        expected_outcome="Lower WER on TORGO severe subgroup.",
        validation_criteria=["WER statistically lower than baseline"],
        status="approved",
    )


def _valid_draft(strategy: str = "custom_from_scratch", justification: str = "") -> dict[str, Any]:
    return {
        "title": "Scattering Sparse Attention Network",
        "model_strategy": strategy,
        "pretrained_justification": justification,
        "research_problem": "Severe dysarthric ASR suffers high WER.",
        "proposed_approach": "Train learnable scattering frontend with sparse cross-attention.",
        "technical_reasoning": "Captures irregular articulatory transitions without pretrained bias.",
        "expected_advantages": ["Domain-tailored acoustic inductive bias"],
        "limitations": ["Sensitive to small-cohort regularization"],
        "implementation_complexity": "medium",
        "dataset_requirements": ["TORGO"],
        "computational_requirements": {"summary": "1x GPU"},
        "evaluation_metrics": ["WER"],
        "relevant_literature": ["Smith et al. 2024"],
        "unresolved_questions": ["Cross-lingual transfer"],
    }


def test_valid_manual_solution_creation():
    svc = SolutionDesignService()
    sol = svc.create_solution(
        {
            "project_id": "proj-1",
            "hypothesis_id": "hyp-1",
            "title": "Manual Custom Model",
            "model_strategy": "custom_from_scratch",
            "research_problem": "High WER on severe speech.",
            "proposed_approach": "Custom CNN-Conformer from scratch.",
            "technical_reasoning": "Explicit pitch/formant inductive bias.",
            "limitations": ["Limited training speakers"],
        },
        owner_id="owner-1",
    )
    assert sol.title == "Manual Custom Model"
    assert sol.model_strategy == "custom_from_scratch"
    assert sol.status == "proposed"


def test_missing_required_fields_and_empty_research_problem_report_field_paths():
    svc = SolutionDesignService()
    with pytest.raises(ResearchInputValidationError) as exc_info:
        svc.create_solution(
            {
                "project_id": "proj-1",
                "hypothesis_id": "hyp-1",
                "title": "",
                "model_strategy": "custom_from_scratch",
                "research_problem": "",
                "proposed_approach": "",
                "technical_reasoning": "",
                "limitations": [],
            },
            owner_id="owner-1",
        )
    paths = {item["field_path"] for item in exc_info.value.validation_errors}
    assert {"title", "research_problem", "proposed_approach", "technical_reasoning", "limitations"} <= paths


def test_invalid_enum_and_pretrained_without_justification_rejected():
    svc = SolutionDesignService()
    with pytest.raises(ResearchInputValidationError) as exc_enum:
        svc.create_solution(
            {**_valid_draft(), "project_id": "proj-1", "hypothesis_id": "hyp-1", "model_strategy": "magic_ai", "implementation_complexity": "extreme"},
            owner_id="owner-1",
        )
    paths = {item["field_path"] for item in exc_enum.value.validation_errors}
    assert "model_strategy" in paths
    assert "implementation_complexity" in paths

    with pytest.raises(ResearchInputValidationError) as exc_just:
        svc.create_solution(
            {**_valid_draft(strategy="pretrained_adaptation", justification=""), "project_id": "proj-1", "hypothesis_id": "hyp-1"},
            owner_id="owner-1",
        )
    assert "pretrained_justification" in json.dumps(exc_just.value.validation_errors)


def test_valid_ai_generated_solution_passes_response_schema_and_forwards_justification():
    captured: list[dict[str, Any]] = []

    class _Provider:
        model = "mock-model"

        def generate(self, prompt, *, response_schema=None, **_kw):
            captured.append({"prompt": prompt, "response_schema": response_schema})
            draft = _valid_draft(strategy="pretrained_adaptation", justification="")
            return LLMResponse(json.dumps({"solutions": [draft]}), "mock-model", "groq")

    svc = SolutionDesignService(_Provider())
    results = svc.generate_solutions(
        _hypothesis(),
        strategies=["pretrained_adaptation"],
        pretrained_justification="Scarce labeled dysarthric speech prevents scratch convergence.",
    )
    assert len(results) == 1
    assert captured[0]["response_schema"] is not None
    assert "Scarce labeled dysarthric speech" in captured[0]["prompt"]
    assert results[0].pretrained_justification == "Scarce labeled dysarthric speech prevents scratch convergence."


def test_generated_invalid_list_item_triggers_bounded_corrective_retry_and_succeeds():
    calls: list[str] = []

    class _RetryProvider:
        model = "mock"

        def generate(self, prompt, **_kw):
            calls.append(prompt)
            if len(calls) == 1:
                bad = _valid_draft()
                bad["expected_advantages"] = [{"name": "not a plain string"}]
                return LLMResponse(json.dumps({"solutions": [bad]}), "mock", "groq")
            assert "CORRECTION REQUIRED" in prompt
            assert "expected_advantages" in prompt
            return LLMResponse(json.dumps({"solutions": [_valid_draft()]}), "mock", "groq")

    results = SolutionDesignService(_RetryProvider()).generate_solutions(_hypothesis())
    assert len(calls) == 2
    assert len(results) == 1


def test_generated_solution_bounded_failure_raises_analysis_parsing_error():
    calls = 0

    class _AlwaysBadProvider:
        model = "mock"

        def generate(self, _prompt, **_kw):
            nonlocal calls
            calls += 1
            bad = _valid_draft()
            bad["limitations"] = [{"text": "wrong type"}]
            return LLMResponse(json.dumps({"solutions": [bad]}), "mock", "groq")

    with pytest.raises(AnalysisParsingError) as exc_info:
        SolutionDesignService(_AlwaysBadProvider()).generate_solutions(_hypothesis())
    assert calls == 2
    assert exc_info.value.retry_attempted is True
    assert any("limitations" in i["field_path"] for i in exc_info.value.validation_errors)


def test_generate_pretrained_without_justification_rejected_before_llm_call():
    class _NeverCall:
        def generate(self, *_a, **_k):
            pytest.fail("LLM must not be called without pretrained_justification")

    with pytest.raises(ResearchInputValidationError) as exc_info:
        SolutionDesignService(_NeverCall()).generate_solutions(
            _hypothesis(),
            strategies=["pretrained_adaptation"],
            pretrained_justification="",
        )
    assert exc_info.value.validation_errors[0]["field_path"] == "pretrained_justification"


def test_route_returns_safe_field_level_422_and_forwards_pretrained_justification(monkeypatch: pytest.MonkeyPatch):
    captured: dict[str, Any] = {}

    class _FakeSvc:
        def create_solution(self, _owner, _ws, _hyp, payload):
            raise ResearchInputValidationError(
                "Invalid solution design payload",
                validation_errors=[
                    {"field_path": "research_problem", "error_type": "string_too_short", "expected": "String should have at least 1 character"}
                ],
            )

        def generate_solutions(self, _owner, _ws, _hyp, *, domain_id="general", strategies=None, pretrained_justification=""):
            captured["domain_id"] = domain_id
            captured["strategies"] = strategies
            captured["pretrained_justification"] = pretrained_justification
            return {"solution_designs": [{"id": "sol-1", "pretrained_justification": pretrained_justification}], "workspace": {"id": "ws-1"}}

    monkeypatch.setattr(gd_routes, "_service", lambda with_llm=False: _FakeSvc())
    client = TestClient(app)

    r_422 = client.post(
        "/api/v1/research/development-workspaces/ws-1/solutions",
        json={"mode": "manual", "hypothesis_id": "hyp-1", "title": "T", "model_strategy": "custom_from_scratch", "research_problem": ""},
    )
    assert r_422.status_code == 422
    detail = r_422.json()["detail"]
    assert detail["message"] == "Invalid solution design payload"
    assert detail["validation_errors"][0]["field_path"] == "research_problem"
    assert "input" not in detail["validation_errors"][0]

    r_gen = client.post(
        "/api/v1/research/development-workspaces/ws-1/solutions",
        json={
            "mode": "generate",
            "hypothesis_id": "hyp-1",
            "strategies": ["pretrained_adaptation"],
            "pretrained_justification": "Transfer learning needed due to small clinical corpus.",
        },
    )
    assert r_gen.status_code == 200
    assert captured["pretrained_justification"] == "Transfer learning needed due to small clinical corpus."
