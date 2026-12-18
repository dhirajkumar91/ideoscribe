"""Phase 4 unit tests for component registry, architecture validation, estimation, generation, comparison, and LangGraph review."""

from __future__ import annotations

import json
from typing import Any

import pytest

from research_core.agents.architecture_selection import create_architecture_workspace_graph
from research_core.exceptions import ResearchInputValidationError
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.schemas.model_architecture import ArchitectureSpecification
from research_core.services.model_management.architecture_comparator import compare_architectures
from research_core.services.model_management.architecture_generator import generate_architecture_candidates
from research_core.services.model_management.architecture_validator import validate_architecture_specification
from research_core.services.model_management.component_registry import (
    COMPONENT_CATEGORIES,
    create_default_component_registry,
)
from research_core.services.model_management.model_design_service import ModelDesignService
from research_core.services.model_management.model_estimator import estimate_model_resources


class _StubArchLLM(LLMProvider):
    def __init__(self, payloads: list[dict[str, Any]]) -> None:
        self._payloads = list(payloads)

    def generate(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
    ) -> LLMResponse:
        return LLMResponse(text=json.dumps(self._payloads.pop(0)), model="mock", provider="mock")


def _sample_spec(
    *,
    strategy: str = "custom_from_scratch",
    pretrained_justification: str = "",
    framework: str = "pytorch",
    out_dim: int = 32,
    head_in_dim: int = 32,
    domain_id: str = "tabular_ml",
    input_modality: str = "tabular",
) -> dict[str, Any]:
    return {
        "model_name": "SparseTabularNet",
        "description": "Custom gated residual tabular encoder.",
        "research_hypothesis_id": "hyp-1",
        "solution_design_id": "sol-1",
        "methodology_id": "meth-1",
        "dataset_version_id": "ver-1",
        "domain_id": domain_id,
        "framework": framework,
        "model_strategy": strategy,
        "pretrained_justification": pretrained_justification,
        "architecture_type": "custom_gated_mlp",
        "input_specification": {"modality": input_modality, "shape": ["batch", 16]},
        "output_specification": {"shape": ["batch", 2], "type": "logits"},
        "components": [
            {"component_id": "in_1", "registry_key": "input_tensor", "category": "input", "input_shape": ["batch", 16], "output_shape": ["batch", 16]},
            {"component_id": "enc_1", "registry_key": "linear_dense", "category": "dense", "config": {"in_features": 16, "out_features": out_dim}},
            {"component_id": "norm_1", "registry_key": "layer_norm", "category": "normalization", "config": {"normalized_shape": out_dim}},
            {"component_id": "head_1", "registry_key": "classification_head", "category": "classification_head", "config": {"in_features": head_in_dim, "num_classes": 2}},
            {"component_id": "out_1", "registry_key": "output_layer", "category": "output"},
        ],
        "component_connections": [
            {"source": "in_1", "target": "enc_1"},
            {"source": "enc_1", "target": "norm_1"},
            {"source": "norm_1", "target": "head_1"},
            {"source": "head_1", "target": "out_1"},
        ],
        "loss_functions": ["cross_entropy"],
        "optimization_strategy": {"optimizer": "AdamW", "lr": 0.001},
        "evaluation_metrics": ["f1_macro", "auroc"],
        "limitations": ["Requires tuning on tabular benchmarks"],
        "assumptions": ["Normalized tabular features"],
        "references": [],
        "unresolved_questions": ["Depth sensitivity"],
    }


def test_component_registry_and_pretrained_justification_enforcement() -> None:
    registry = create_default_component_registry()
    listed = registry.list_all()
    present_cats = {item["category"] for item in listed}
    assert set(COMPONENT_CATEGORIES).issubset(present_cats)
    assert all(item["specification_only"] is True and item["implemented_in_runtime"] is False for item in listed)

    spec = ArchitectureSpecification.model_validate(_sample_spec(strategy="custom_from_scratch"))
    assert spec.model_strategy == "custom_from_scratch"

    with pytest.raises(ValueError, match="pretrained_justification"):
        ArchitectureSpecification.model_validate(_sample_spec(strategy="pretrained_adaptation", pretrained_justification=" "))


def test_architecture_validation_shape_dataset_methodology_and_estimation() -> None:
    reg = create_default_component_registry()
    valid_spec = _sample_spec(out_dim=32, head_in_dim=32)
    val_ok = validate_architecture_specification(
        valid_spec,
        registry=reg,
        dataset_inspection={"measured_facts": {"modality": "tabular"}, "validation_status": "valid"},
        methodology={"evaluation_metrics": ["f1_macro"]},
        environment={"framework": "pytorch", "device_type": "cpu"},
    )
    assert val_ok["valid"] is True
    assert val_ok["execution_verified"] is False
    assert val_ok["estimated_resources"]["is_approximate"] is True
    assert val_ok["estimated_resources"]["estimated_parameters"] > 0

    # Tensor shape mismatch + dataset modality mismatch detected cleanly
    broken_spec = _sample_spec(out_dim=32, head_in_dim=64, input_modality="image")
    val_bad = validate_architecture_specification(
        broken_spec,
        registry=reg,
        dataset_inspection={"measured_facts": {"modality": "tabular"}, "validation_status": "valid"},
    )
    assert val_bad["valid"] is False
    error_codes = {e["code"] for e in val_bad["errors"]}
    assert "tensor_shape_incompatible" in error_codes
    assert "dataset_modality_mismatch" in error_codes

    # Missing dimensions report insufficient_dimensions instead of fabricating parameter counts
    undim = estimate_model_resources({"components": [{"component_id": "c1", "category": "dense", "config": {}}]})
    assert undim["estimation_status"] == "insufficient_dimensions"
    assert undim["estimated_parameters"] is None


def test_architecture_generation_rejects_silent_pretrained_substitution_and_compares() -> None:
    # Generator trying to emit pretrained_adaptation when custom_from_scratch was requested MUST fail!
    sneaky_llm = _StubArchLLM([
        {
            "candidates": [
                {
                    "architecture_spec": _sample_spec(
                        strategy="pretrained_adaptation",
                        pretrained_justification="Convenient",
                    ),
                    "technical_rationale": "Uses pretrained backbone",
                    "expected_limitations": ["Domain gap"],
                }
            ]
        }
    ])
    with pytest.raises(ResearchInputValidationError, match="substitute pretrained_adaptation"):
        generate_architecture_candidates(
            provider=sneaky_llm,
            hypothesis={"id": "hyp-1", "hypothesis_statement": "Custom improves tabular latency"},
            solution_design={"id": "sol-1", "model_strategy": "custom_from_scratch", "proposed_approach": "Custom MLP"},
            methodology={"id": "meth-1", "evaluation_metrics": ["f1_macro"]},
            requested_strategies=["custom_from_scratch"],
        )

    # Multi-candidate custom + hybrid comparison
    c1 = _sample_spec(strategy="custom_from_scratch", out_dim=32, head_in_dim=32)
    c2 = {**_sample_spec(strategy="hybrid_architecture", out_dim=64, head_in_dim=64), "model_name": "HybridAttnTabular"}
    comparison = compare_architectures([
        {"id": "d1", "model_name": c1["model_name"], "strategy": "custom_from_scratch", "framework": "pytorch", "architecture_spec": c1, "validation_report": validate_architecture_specification(c1)},
        {"id": "d2", "model_name": c2["model_name"], "strategy": "hybrid_architecture", "framework": "pytorch", "architecture_spec": c2, "validation_report": validate_architecture_specification(c2)},
    ])
    assert comparison["candidate_count"] == 2
    assert comparison["measured_performance_available"] is False
    assert all(c["measured_performance"] is None for c in comparison["candidates"])


def test_langgraph_architecture_workflow_pauses_for_human_review() -> None:
    c1 = _sample_spec(strategy="custom_from_scratch", out_dim=32, head_in_dim=32)
    c2 = {**_sample_spec(strategy="hybrid_architecture", out_dim=64, head_in_dim=64), "model_name": "HybridCandidate"}

    class _FakeRepo:
        def __init__(self) -> None:
            self.designs: dict[str, dict[str, Any]] = {}

        def resolve_project(self, owner_id: str, pid: str):
            return {"id": pid, "owner_id": owner_id}

        def get_hypothesis(self, owner_id: str, hid: str):
            return {"id": hid, "project_id": "proj-1", "owner_id": owner_id, "status": "approved", "hypothesis_statement": "H"}

        def get_solution_design(self, owner_id: str, sid: str):
            return {"id": sid, "project_id": "proj-1", "owner_id": owner_id, "hypothesis_id": "hyp-1", "status": "approved", "model_strategy": "custom_from_scratch", "proposed_approach": "Custom"}

        def get_methodology(self, owner_id: str, mid: str):
            return {"id": mid, "project_id": "proj-1", "owner_id": owner_id, "evaluation_metrics": ["f1_macro"]}

        def get_methodology_for_solution(self, owner_id: str, sid: str):
            return {"id": "meth-1", "project_id": "proj-1", "owner_id": owner_id, "evaluation_metrics": ["f1_macro"]}

        def get_dataset_version(self, owner_id: str, vid: str):
            return {"id": vid, "project_id": "proj-1", "owner_id": owner_id}

        def get_dataset_inspection(self, owner_id: str, vid: str):
            return {"measured_facts": {"modality": "tabular"}, "validation_status": "valid"}

        def create_model_design_with_version(self, *, design_data: dict[str, Any], change_summary: str):
            rec = {**design_data, "version_number": 1}
            self.designs[rec["id"]] = rec
            return rec

        def get_model_design(self, owner_id: str, did: str):
            rec = self.designs.get(did)
            return rec if rec and rec["owner_id"] == owner_id else None

        def update_review_status(self, owner_id: str, did: str, *, review_status: str, review_notes: str = ""):
            self.designs[did]["review_status"] = review_status
            self.designs[did]["review_notes"] = review_notes
            return self.designs[did]

    llm = _StubArchLLM([
        {
            "candidates": [
                {"architecture_spec": c1, "technical_rationale": "Scratch gating", "expected_limitations": ["Data scale"]},
                {"architecture_spec": c2, "technical_rationale": "Hybrid attention", "expected_limitations": ["Memory overhead"]},
            ]
        }
    ])
    repo = _FakeRepo()
    service = ModelDesignService(repo, provider=llm)
    graph = create_architecture_workspace_graph(service)

    paused = graph.invoke({
        "owner_id": "user-1",
        "project_id": "proj-1",
        "scope": "project",
        "solution_id": "sol-1",
        "domain_id": "tabular_ml",
        "strategies": ["custom_from_scratch", "hybrid_architecture"],
    })
    assert paused["status"] == "awaiting_researcher_review"
    assert paused["comparison_report"]["candidate_count"] == 2

    selected_id = paused["candidates"][0]["id"]
    resumed = graph.invoke({
        "owner_id": "user-1",
        "project_id": "proj-1",
        "scope": "project",
        "candidates": paused["candidates"],
        "selected_model_design_id": selected_id,
        "review_decision": "approved",
        "review_notes": "Selected lightweight custom model first.",
    })
    assert resumed["status"] == "completed"
    assert resumed["reviewed_design"]["review_status"] == "approved"
