"""Phase 5 unit tests for multi-framework code generation, AST validation, repair immutability, workspace security, and LangGraph review."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from execution.code_workspace.file_manager import WorkspaceFileManager
from research_core.agents.code_review import create_code_workspace_graph
from research_core.exceptions import ResearchInputValidationError
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.services.code_generation.code_generation_service import CodeGenerationService
from research_core.services.code_generation.code_repair_service import generate_repair_proposal
from research_core.services.code_generation.project_generator import assemble_code_project_files
from research_core.services.code_validation.architecture_consistency import validate_code_project
from research_core.storage.base import StorageSecurityError


class _StubCodeLLM(LLMProvider):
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
        return LLMResponse(text=json.dumps(self._payloads.pop(0)), model="mock-gemini", provider="mock")


def _arch_spec(*, framework: str = "pytorch", strategy: str = "custom_from_scratch", unknown_component: bool = False) -> dict[str, Any]:
    comps = [
        {"component_id": "in_block", "registry_key": "input_tensor", "category": "input"},
        {"component_id": "attn_block", "registry_key": "multihead_attention", "category": "attention", "config": {"embed_dim": 32, "num_heads": 4}},
        {"component_id": "fusion_block", "registry_key": "gated_feature_fusion", "category": "feature_fusion", "config": {"in_features": 32, "out_features": 32}},
        {"component_id": "head_block", "registry_key": "classification_head", "category": "classification_head", "config": {"in_features": 32, "num_classes": 3}},
    ]
    if unknown_component:
        comps.append({"component_id": "magic_box", "registry_key": "nonexistent_magic_op", "category": "custom"})
    return {
        "model_name": "HybridAttnNet",
        "description": "Custom sequence attention model",
        "research_hypothesis_id": "hyp-1",
        "solution_design_id": "sol-1",
        "methodology_id": "meth-1",
        "dataset_version_id": "ver-1",
        "domain_id": "nlp",
        "framework": framework,
        "model_strategy": strategy,
        "architecture_type": "custom_attention",
        "input_specification": {"modality": "text"},
        "output_specification": {"shape": ["batch", 3]},
        "components": comps,
        "loss_functions": ["cross_entropy"],
        "evaluation_metrics": ["f1_macro", "accuracy"],
        "limitations": ["Quadratic attention complexity"],
    }


@pytest.mark.parametrize(("framework", "expected_symbol"), [
    ("pytorch", "def forward("),
    ("tensorflow", "def call("),
    ("jax", "def __call__("),
])
def test_multi_framework_project_generation_and_static_validation(framework: str, expected_symbol: str) -> None:
    spec = _arch_spec(framework=framework, strategy="hybrid_architecture")
    assembled = assemble_code_project_files(
        architecture_spec=spec,
        framework=framework,
        methodology={"id": "meth-1", "evaluation_metrics": ["f1_macro"], "hyperparameters": {}},
        dataset_version={"id": "ver-1", "storage_uri": "local://dataset/u1/p1/ds1/corpus.jsonl"},
        dataset_split={"id": "sp-1", "random_seed": 42, "split_assignments": {"train": ["r1", "r2"], "validation": ["r3"], "test": ["r4"]}},
    )
    files = assembled["files"]
    assert "learning_rate_not_specified_in_methodology" in assembled["unresolved_hyperparameters"]
    assert expected_symbol in files["src/models/model.py"]
    assert "local://dataset/u1/p1/ds1/corpus.jsonl" in files["src/data/pipeline.py"]
    assert "r4" in files["src/data/pipeline.py"]
    assert "f1_macro" in files["src/evaluation/evaluator.py"]

    report = validate_code_project(
        files,
        architecture_spec=spec,
        framework=framework,
        methodology={"evaluation_metrics": ["f1_macro"]},
        dataset_split={"id": "sp-1"},
    )
    assert report["valid"] is True
    assert report["execution_verified"] is False


def test_unsupported_component_stops_generation_and_validation_catches_syntax_and_imports() -> None:
    bad_spec = _arch_spec(unknown_component=True)
    with pytest.raises(ResearchInputValidationError, match="unsupported architecture component"):
        assemble_code_project_files(
            architecture_spec=bad_spec,
            framework="pytorch",
            methodology={"id": "meth-1"},
            dataset_version=None,
            dataset_split=None,
        )

    valid_spec = _arch_spec(framework="pytorch")
    assembled = assemble_code_project_files(
        architecture_spec=valid_spec,
        framework="pytorch",
        methodology={"id": "meth-1", "evaluation_metrics": ["f1_macro"], "hyperparameters": {"lr": 0.001, "epochs": 5}},
        dataset_version=None,
        dataset_split=None,
    )
    broken_files = dict(assembled["files"])
    broken_files["src/models/model.py"] = "import subprocess\ndef broken(:\n"

    report = validate_code_project(broken_files, architecture_spec=valid_spec, framework="pytorch")
    assert report["valid"] is False
    codes = {e["code"] for e in report["errors"]}
    assert "python_syntax_error" in codes
    assert "missing_model_class" in codes

    # Non-syntax-broken unsafe import triggers forbidden_import & forbidden_dynamic_execution
    unsafe_files = dict(assembled["files"])
    unsafe_files["src/evaluation/evaluator.py"] += "\nimport subprocess\ndef sneak():\n    eval('1+1')\n"
    unsafe_report = validate_code_project(unsafe_files, architecture_spec=valid_spec, framework="pytorch")
    unsafe_codes = {e["code"] for e in unsafe_report["errors"]}
    assert {"forbidden_import", "forbidden_dynamic_execution"}.issubset(unsafe_codes)


def test_workspace_security_blocks_traversal_and_symlinks(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    fm = WorkspaceFileManager(root)
    fm.write_file("src/ok.py", "x = 1\n")

    with pytest.raises(StorageSecurityError, match="traversal"):
        fm.write_file("../../outside.py", "bad = True")
    with pytest.raises(StorageSecurityError, match="Absolute"):
        fm.read_file("/etc/passwd")

    outside = tmp_path / "secret.txt"
    outside.write_text("top-secret", encoding="utf-8")
    link_path = root / "src" / "evil_link.py"
    try:
        os.symlink(outside, link_path)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation requires elevated privileges on this Windows host")

    with pytest.raises(StorageSecurityError, match="Symlink"):
        fm.read_file("src/evil_link.py")


def test_repair_proposal_preserves_original_and_langgraph_pauses_for_review(tmp_path: Path) -> None:
    spec = _arch_spec(framework="pytorch")
    assembled = assemble_code_project_files(
        architecture_spec=spec,
        framework="pytorch",
        methodology={"id": "meth-1", "evaluation_metrics": ["f1_macro"], "hyperparameters": {"lr": 0.001, "epochs": 3}},
        dataset_version=None,
        dataset_split=None,
    )
    good_model = assembled["files"]["src/models/model.py"]

    broken_files = dict(assembled["files"])
    broken_files["src/models/model.py"] = "class Incomplete:\n    pass\n"
    val_bad = validate_code_project(broken_files, architecture_spec=spec, framework="pytorch")
    assert val_bad["valid"] is False

    repair_llm = _StubCodeLLM([
        {
            "edits": [
                {
                    "file": "src/models/model.py",
                    "explanation": "Restored HybridAttnNet nn.Module with all components.",
                    "content": good_model,
                }
            ]
        }
    ])
    proposal = generate_repair_proposal(
        current_files=broken_files,
        validation_report=val_bad,
        architecture_spec=spec,
        framework="pytorch",
        provider=repair_llm,
    )
    assert proposal["status"] == "proposed_awaiting_researcher_approval"
    assert proposal["requires_researcher_approval"] is True
    assert proposal["validation_report"]["valid"] is True
    assert broken_files["src/models/model.py"] == "class Incomplete:\n    pass\n"  # Original untouched!

    # LangGraph code generation + review gate
    from execution.code_workspace.project_manager import CodeWorkspaceProjectManager

    class _FakeRepo:
        def __init__(self) -> None:
            self.projects: dict[str, dict[str, Any]] = {}
            self.versions: dict[str, list[dict[str, Any]]] = {}

        def get_model_design(self, owner_id: str, did: str):
            return {
                "id": did,
                "project_id": "proj-1",
                "owner_id": owner_id,
                "methodology_id": "meth-1",
                "dataset_version_id": None,
                "model_name": "HybridAttnNet",
                "framework": "pytorch",
                "strategy": "custom_from_scratch",
                "architecture_spec": spec,
                "validation_report": {"valid": True},
                "review_status": "approved",
            }

        def get_methodology(self, owner_id: str, mid: str):
            return {"id": mid, "evaluation_metrics": ["f1_macro"], "hyperparameters": {"lr": 0.001, "epochs": 3}}

        def get_latest_architecture_version(self, owner_id: str, did: str):
            return {"id": "av-1", "version_number": 1}

        def create_code_project_with_version(self, *, project_data: dict[str, Any], version_data: dict[str, Any], file_entries: list[dict[str, Any]]):
            cp = {**project_data, "current_version_number": 1}
            ver = {**version_data, "id": "cv-1", "code_project_id": cp["id"]}
            self.projects[cp["id"]] = cp
            self.versions[cp["id"]] = [ver]
            return {"code_project": cp, "version": ver}

        def get_code_project(self, owner_id: str, cpid: str):
            cp = self.projects.get(cpid)
            return cp if cp and cp["owner_id"] == owner_id else None

        def update_validation(self, **kwargs: Any):
            cp = self.projects[kwargs["code_project_id"]]
            cp["validation_status"] = kwargs["validation_status"]
            cp["validation_report"] = kwargs["validation_report"]

        def approve_code_project(self, *, owner_id: str, code_project_id: str, review_notes: str = ""):
            cp = self.projects[code_project_id]
            cp["review_status"] = "approved"
            cp["review_notes"] = review_notes
            return cp

    fake_repo = _FakeRepo()
    svc = CodeGenerationService(fake_repo, workspace_manager=CodeWorkspaceProjectManager(tmp_path / "models_ws"))
    graph = create_code_workspace_graph(svc)

    paused = graph.invoke({
        "owner_id": "user-1",
        "project_id": "proj-1",
        "scope": "project",
        "model_design_id": "md-1",
    })
    assert paused["status"] == "awaiting_researcher_review"
    assert paused["code_project"]["review_status"] == "proposed"

    resumed = graph.invoke({
        "owner_id": "user-1",
        "project_id": "proj-1",
        "scope": "project",
        "code_project": paused["code_project"],
        "validation_report": paused["validation_report"],
        "review_decision": "approved",
        "review_notes": "Code structure approved for Phase 6 runner",
    })
    assert resumed["status"] == "completed"
    assert resumed["code_project"]["review_status"] == "approved"
