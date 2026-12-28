"""Regression tests for Stage 4 architecture generation prompt contract, normalization & retries."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.routes import gap_development as gd_routes
from main import app
from research_core.exceptions import (
    AnalysisParsingError,
    ProviderConfigurationError,
    ProviderGenerationError,
)
from research_core.providers.llm.base import LLMResponse
from research_core.providers.llm.errors import ClassifiedProviderError
from research_core.services.model_management.architecture_generator import (
    generate_architecture_candidates,
)

_HYP = {"id": "hyp-1", "hypothesis_statement": "Sparse attention reduces severe dysarthric WER."}
_SOL = {"id": "sol-1", "model_strategy": "custom_from_scratch", "proposed_approach": "Custom CNN-Attention", "technical_reasoning": "Explicit inductive bias"}
_METH = {"id": "meth-1", "proposed_method": "Scattering frontend", "architecture_description": "2-stage encoder", "evaluation_metrics": ["WER"]}


def _valid_candidate(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "model_name": "ScatteringSparseNet",
        "description": "Custom scattering frontend with sparse attention encoder.",
        "architecture_type": "custom_neural_architecture",
        "model_strategy": "custom_from_scratch",
        "pretrained_justification": "",
        "technical_rationale": "Tailored to irregular dysarthric acoustics.",
        "input_shape": ["batch", 1, 16000],
        "output_shape": ["batch", 29],
        "components": [
            {
                "component_id": "enc_1",
                "registry_key": "linear_projection",
                "category": "projection",
                "description": "Input projection",
                "config_json": json.dumps({"in_features": 128, "out_features": 64}),
                "input_shape": ["batch", 128],
                "output_shape": ["batch", 64],
            }
        ],
        "component_connections": [],
        "loss_functions": ["CTCLoss"],
        "evaluation_metrics": ["WER"],
        "limitations": ["Requires careful regularization"],
        "expected_advantages": ["No pretrained bias"],
        "expected_limitations": ["Small cohort sensitivity"],
        "suggested_baselines": ["Baseline CNN"],
        "suggested_ablation_studies": ["Remove sparse mask"],
        "implementation_complexity": "medium",
    }
    base.update(overrides)
    return base


class _SeqProvider:
    def __init__(self, responses: list[Any]):
        self.responses = list(responses)
        self.prompts: list[str] = []
        self.schemas: list[Any] = []

    def generate(self, prompt: str, *, response_schema=None, **_kw):
        self.prompts.append(prompt)
        self.schemas.append(response_schema)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMResponse(item, "mock-model", "groq")


def _gen(provider: _SeqProvider, **kw):
    return generate_architecture_candidates(
        provider=provider,
        hypothesis=_HYP,
        solution_design=_SOL,
        methodology=_METH,
        framework="pytorch",
        count=1,
        **kw,
    )


def test_valid_flat_candidate_and_explicit_prompt_contract():
    prov = _SeqProvider([json.dumps({"candidates": [_valid_candidate()]})])
    bundles = _gen(prov)
    assert len(bundles) == 1
    assert bundles[0].architecture_spec.model_name == "ScatteringSparseNet"
    assert prov.schemas[0] is not None
    # Explicit JSON contract keys must be in the prompt text for json_object-only providers.
    for key in ('"model_name"', '"description"', '"model_strategy"', '"technical_rationale"', '"components"', '"component_connections"'):
        assert key in prov.prompts[0]


def test_nested_architecture_spec_lifts_outer_metadata():
    nested = {
        "model_name": "OuterModelName",
        "description": "Outer description lifted into architecture_spec.",
        "model_strategy": "hybrid_architecture",
        "architecture_spec": {
            "architecture_type": "hybrid",
            "input_shape": ["batch", 128],
            "output_shape": ["batch", 10],
            "components": _valid_candidate()["components"],
            "loss_functions": ["CrossEntropyLoss"],
            "evaluation_metrics": ["F1"],
            "limitations": ["Integration complexity"],
        },
        "technical_rationale": "Combines custom encoder with fusion head.",
        "expected_limitations": ["Integration complexity"],
    }
    prov = _SeqProvider([json.dumps({"candidates": [nested]})])
    bundles = _gen(prov, requested_strategies=["hybrid_architecture"])
    spec = bundles[0].architecture_spec
    assert spec.model_name == "OuterModelName"
    assert spec.description == "Outer description lifted into architecture_spec."
    assert spec.model_strategy == "hybrid_architecture"


def test_unambiguous_aliases_normalized_without_weakening_schema():
    aliased = _valid_candidate()
    aliased["name"] = aliased.pop("model_name")
    aliased["summary"] = aliased.pop("description")
    aliased["strategy"] = aliased.pop("model_strategy")
    prov = _SeqProvider([json.dumps({"candidates": [aliased]})])
    bundles = _gen(prov)
    spec = bundles[0].architecture_spec
    assert spec.model_name == "ScatteringSparseNet"
    assert spec.description == "Custom scattering frontend with sparse attention encoder."
    assert spec.model_strategy == "custom_from_scratch"


def test_missing_required_fields_triggers_corrective_retry_then_succeeds():
    incomplete = _valid_candidate()
    del incomplete["model_name"]
    del incomplete["description"]
    del incomplete["model_strategy"]
    prov = _SeqProvider([
        json.dumps({"candidates": [incomplete]}),
        json.dumps({"candidates": [_valid_candidate()]}),
    ])
    bundles = _gen(prov)
    assert len(prov.prompts) == 2
    assert "CORRECTION REQUIRED" in prov.prompts[1]
    assert "architecture_spec.model_name" in prov.prompts[1]
    assert "architecture_spec.description" in prov.prompts[1]
    assert "architecture_spec.model_strategy" in prov.prompts[1]
    assert bundles[0].architecture_spec.model_name == "ScatteringSparseNet"


def test_missing_required_fields_retry_exhaustion_reports_exact_issues():
    incomplete = _valid_candidate()
    del incomplete["model_name"]
    del incomplete["description"]
    del incomplete["model_strategy"]
    prov = _SeqProvider([
        json.dumps({"candidates": [incomplete]}),
        json.dumps({"candidates": [incomplete]}),
    ])
    with pytest.raises(AnalysisParsingError) as exc_info:
        _gen(prov)
    assert len(prov.prompts) == 2
    assert exc_info.value.retry_attempted is True
    assert exc_info.value.error_category == "schema_validation"
    paths = {i["field_path"] for i in exc_info.value.validation_errors}
    assert {"architecture_spec.model_name", "architecture_spec.description", "architecture_spec.model_strategy"} <= paths


def test_invalid_enum_and_missing_pretrained_justification_rejected():
    bad_enum = _valid_candidate(model_strategy="invented_strategy")
    prov = _SeqProvider([
        json.dumps({"candidates": [bad_enum]}),
        json.dumps({"candidates": [bad_enum]}),
    ])
    with pytest.raises(AnalysisParsingError) as exc_info:
        _gen(prov)
    assert any("model_strategy" in i["field_path"] for i in exc_info.value.validation_errors)

    bad_pre = _valid_candidate(model_strategy="pretrained_adaptation", pretrained_justification="")
    prov_pre = _SeqProvider([
        json.dumps({"candidates": [bad_pre]}),
        json.dumps({"candidates": [bad_pre]}),
    ])
    with pytest.raises(AnalysisParsingError):
        _gen(prov_pre, requested_strategies=["pretrained_adaptation"])


def test_invalid_nested_component_structure_rejected():
    bad_comp = _valid_candidate(components=[{"component_id": "c1"}])  # missing registry_key & category
    prov = _SeqProvider([
        json.dumps({"candidates": [bad_comp]}),
        json.dumps({"candidates": [bad_comp]}),
    ])
    with pytest.raises(AnalysisParsingError) as exc_info:
        _gen(prov)
    paths = {i["field_path"] for i in exc_info.value.validation_errors}
    assert any("registry_key" in p for p in paths)


def test_incomplete_and_malformed_json_classified_distinctly():
    prov_inc = _SeqProvider(['{"candidates": [{"model_name": "CutOff', '{"candidates": [{"model_name": "CutOff'])
    with pytest.raises(AnalysisParsingError) as exc_inc:
        _gen(prov_inc)
    assert exc_inc.value.error_category == "incomplete_json"
    assert "PREVIOUS OUTPUT TRUNCATED" in prov_inc.prompts[1]

    prov_bad = _SeqProvider(["not json at all", "still not json"])
    with pytest.raises(AnalysisParsingError) as exc_bad:
        _gen(prov_bad)
    assert exc_bad.value.error_category == "json_invalid"


@pytest.mark.parametrize(
    "provider_exc",
    [
        ClassifiedProviderError("TPM limit", category="rate_limited", provider="groq", http_status=429, retryable=True),
        ProviderGenerationError("Upstream error"),
        ProviderConfigurationError("No eligible model"),
    ],
)
def test_genuine_provider_failures_do_not_trigger_schema_retry(provider_exc):
    prov = _SeqProvider([provider_exc])
    with pytest.raises(type(provider_exc)):
        _gen(prov)
    assert len(prov.prompts) == 1


def test_route_returns_structured_502_details_for_analysis_parsing_error(monkeypatch: pytest.MonkeyPatch):
    class _FakeSvc:
        def create_or_generate_architecture(self, *_a, **_k):
            raise AnalysisParsingError(
                "Generated candidate failed ArchitectureSpecification validation after corrective retry.",
                validation_errors=[
                    {"field_path": "architecture_spec.model_name", "error_type": "missing", "expected": "Field required"}
                ],
                retry_attempted=True,
                error_category="schema_validation",
            )

    monkeypatch.setattr(gd_routes, "_service", lambda with_llm=False: _FakeSvc())
    client = TestClient(app)
    resp = client.post(
        "/api/v1/research/development-workspaces/ws-1/architectures",
        json={"mode": "generate", "solution_id": "sol-1", "methodology_id": "meth-1", "framework": "pytorch"},
    )
    assert resp.status_code == 502
    detail = resp.json()["detail"]
    assert detail["error_type"] == "AnalysisParsingError"
    assert detail["category"] == "schema_validation"
    assert detail["retry_attempted"] is True
    assert detail["validation_errors"][0]["field_path"] == "architecture_spec.model_name"
