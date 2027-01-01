"""Regression tests for Stage 6 canonical frameworks, synthetic validation & dataset inheritance."""

from __future__ import annotations

import ast
import hashlib
import json
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from execution.code_workspace.workspace_manifest import WorkspaceManifest
from execution.environments.environment_service import ResearchEnvironmentService
from execution.jobs.eligibility import ExecutionEligibilityError, validate_execution_eligibility
from execution.sandbox.environment_preparer import resolve_approved_base_image
from research_core.frameworks import canonical_framework, frameworks_compatible
from research_core.schemas.execution import ExecutionRequestConfig
from research_core.services.code_generation.code_generation_service import CodeGenerationService
from research_core.services.code_generation.project_generator import assemble_code_project_files


# 1, 2, 3: Canonical framework normalization & compatibility
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("torch", "pytorch"),
        ("pytorch", "pytorch"),
        ("PYTORCH", "pytorch"),
        ("tf", "tensorflow"),
        ("tensorflow", "tensorflow"),
        ("jax", "jax"),
        ("none", "none"),
        ("", ""),
    ],
)
def test_canonical_framework_aliases(raw: str, expected: str):
    assert canonical_framework(raw) == expected


def test_framework_compatibility_matrix():
    assert frameworks_compatible("torch", "pytorch") is True
    assert frameworks_compatible("pytorch", "torch") is True
    assert frameworks_compatible("tf", "tensorflow") is True
    assert frameworks_compatible("tensorflow", "tf") is True
    assert frameworks_compatible("jax", "jax") is True
    assert frameworks_compatible("none", "pytorch") is True
    assert frameworks_compatible("torch", "tensorflow") is False
    assert frameworks_compatible("jax", "pytorch") is False


# 5: Docker base image resolution accepts aliases
def test_resolve_approved_base_image_accepts_aliases():
    assert resolve_approved_base_image(framework="torch", gpu_requested=False) == resolve_approved_base_image(framework="pytorch", gpu_requested=False)
    assert resolve_approved_base_image(framework="tf", gpu_requested=False) == resolve_approved_base_image(framework="tensorflow", gpu_requested=False)
    assert "pytorch" in resolve_approved_base_image(framework="torch", gpu_requested=True)


# Helper building valid execution repo fixtures
def _make_manifest(files: dict[str, str]) -> dict[str, Any]:
    entries = {
        path: {"sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(), "size_bytes": len(content.encode("utf-8"))}
        for path, content in files.items()
    }
    return WorkspaceManifest(
        code_project_id="cp-1",
        version_number=1,
        owner_id="owner-1",
        project_id="proj-1",
        files=entries,
        total_size_bytes=sum(v["size_bytes"] for v in entries.values()),
        file_count=len(entries),
    ).seal().model_dump(mode="json")


def _make_exec_repo(
    *,
    cp_framework: str = "pytorch",
    env_framework: str = "torch",  # existing DB row storing 'torch'
    cp_dataset_ver_id: str | None = None,
):
    files = {
        "requirements.txt": "torch>=2.2.0\nnumpy>=1.26.0\n",
        "src/training/trainer.py": "print('train')\n",
        "src/evaluation/validate_runtime.py": "print('validate')\n",
    }
    return SimpleNamespace(
        get_code_project=lambda _o, cid: {
            "id": cid,
            "owner_id": "owner-1",
            "project_id": "proj-1",
            "model_design_id": "md-1",
            "architecture_version_id": "arch-1",
            "dataset_version_id": cp_dataset_ver_id,
            "methodology_id": "meth-1",
            "framework": cp_framework,
            "review_status": "approved",
            "current_version_number": 1,
        },
        get_code_version=lambda _o, _cid, **_k: {
            "id": "cv-1",
            "version_number": 1,
            "is_approved": True,
            "status": "committed",
            "manifest": _make_manifest(files),
            "files_snapshot": files,
            "validation_report": {"valid": True, "errors": []},
        },
        get_model_design=lambda _o, _mid: {"id": "md-1", "project_id": "proj-1", "review_status": "approved"},
        get_architecture_version=lambda _o, _aid: {"id": "arch-1", "is_locked": True, "review_status": "approved"},
        get_dataset_version=lambda _o, did: {"id": did, "project_id": "proj-1", "is_locked": True, "sha256": "deadbeef"},
        get_dataset_split=lambda _o, sid: {
            "id": sid,
            "project_id": "proj-1",
            "version_id": "dv-1",
            "status": "approved",
            "leakage_check_passed": True,
        },
        get_methodology=lambda _o, _mid: {"id": "meth-1", "project_id": "proj-1", "version": 1},
        get_environment=lambda _o, eid: {
            "id": eid,
            "owner_id": "owner-1",
            "project_id": "proj-1",
            "framework": env_framework,
            "is_active": True,
            "validation_status": "valid_with_warnings",
        },
    )


class _AvailExec:
    def detect_capabilities(self):
        return {
            "overall_available": True,
            "runtime_version": "29.7.2",
            "linux_containers_supported": True,
            "gpu_container_supported": False,
        }


# 4 & 8: Existing DB row with framework='torch' is compatible with code project 'pytorch'; real training still requires approved split
def test_torch_env_row_compatible_with_pytorch_code_project():
    repo = _make_exec_repo(cp_framework="pytorch", env_framework="torch")
    req = ExecutionRequestConfig(
        environment_id="env-1",
        dataset_version_id="dv-1",
        dataset_split_id="sp-1",
        entry_point="src/training/trainer.py",
        training_config={"execution_type": "training"},
    )
    res = validate_execution_eligibility(
        repo=repo, owner_id="owner-1", code_project_id="cp-1", request=req, executor=_AvailExec()
    )
    assert res["provenance"]["framework"] == "pytorch"

    # Truly incompatible pair still rejected
    bad_repo = _make_exec_repo(cp_framework="tensorflow", env_framework="torch")
    with pytest.raises(ExecutionEligibilityError, match="incompatible"):
        validate_execution_eligibility(
            repo=bad_repo, owner_id="owner-1", code_project_id="cp-1", request=req, executor=_AvailExec()
        )


def test_real_training_requires_approved_split_but_synthetic_does_not():
    repo = _make_exec_repo(cp_framework="pytorch", env_framework="torch", cp_dataset_ver_id=None)

    # Synthetic smoke test omits dataset_version_id and dataset_split_id -> ALLOWED
    syn_req = ExecutionRequestConfig(
        environment_id="env-1",
        entry_point="src/evaluation/validate_runtime.py",
        training_config={"execution_type": "synthetic"},
    )
    syn_res = validate_execution_eligibility(
        repo=repo, owner_id="owner-1", code_project_id="cp-1", request=syn_req, executor=_AvailExec()
    )
    assert syn_res["dataset_version"] is None
    assert syn_res["dataset_split"] is None
    assert syn_res["provenance"]["execution_type"] == "synthetic"

    # Real training omitting dataset_version_id / dataset_split_id -> REJECTED
    train_req = ExecutionRequestConfig(
        environment_id="env-1",
        entry_point="src/training/trainer.py",
        training_config={"execution_type": "training"},
    )
    with pytest.raises(ExecutionEligibilityError, match="needs your dataset"):
        validate_execution_eligibility(
            repo=repo, owner_id="owner-1", code_project_id="cp-1", request=train_req, executor=_AvailExec()
        )


# 6: Generated project includes syntactically valid src/evaluation/validate_runtime.py
def test_project_generator_creates_validate_runtime_entrypoint():
    spec = {
        "model_name": "SmokeTestNet",
        "model_strategy": "custom_from_scratch",
        "framework": "pytorch",
        "research_hypothesis_id": "hyp-1",
        "methodology_id": "meth-1",
        "input_specification": {"shape": ["batch", 16]},
        "components": [
            {"component_id": "fc_1", "registry_key": "linear_dense", "category": "dense", "config": {"in_features": 16, "out_features": 4}}
        ],
        "component_connections": [],
        "evaluation_metrics": ["accuracy"],
    }
    assembled = assemble_code_project_files(
        architecture_spec=spec,
        framework="pytorch",
        methodology={"id": "meth-1", "evaluation_metrics": ["accuracy"]},
        dataset_version={"id": "dv-123", "storage_uri": "local://datasets/dv-123"},
        dataset_split={"id": "sp-456", "random_seed": 42, "split_assignments": {"train": ["1"], "validation": ["2"], "test": ["3"]}},
    )
    files = assembled["files"]
    assert "src/evaluation/validate_runtime.py" in files
    ast.parse(files["src/evaluation/validate_runtime.py"])
    from research_core.services.code_validation.architecture_consistency import validate_code_project
    report = validate_code_project(
        files,
        architecture_spec=spec,
        framework="pytorch",
        methodology={"evaluation_metrics": ["accuracy"]},
        dataset_split={"id": "sp-456"},
    )
    assert report["valid"] is True, report["errors"]
    cfg = yaml.safe_load(files["config.yaml"])
    assert cfg["dataset_version_id"] == "dv-123"
    assert cfg["dataset_split_id"] == "sp-456"
    assert "dv-123" in files["src/data/pipeline.py"]
    assert "sp-456" in files["src/data/pipeline.py"]


# 9 & 10: CodeGenerationService inherits workspace dataset_version_id when model_design has None
def test_code_generation_inherits_dataset_version_id_when_model_design_is_null(tmp_path):
    from execution.code_workspace.project_manager import CodeWorkspaceProjectManager

    captured: dict[str, Any] = {}
    spec = {
        "model_name": "InheritedDSNet",
        "model_strategy": "custom_from_scratch",
        "framework": "pytorch",
        "research_hypothesis_id": "hyp-1",
        "methodology_id": "meth-1",
        "input_specification": {"shape": ["batch", 16]},
        "components": [
            {"component_id": "fc_1", "registry_key": "linear_dense", "category": "dense", "config": {"in_features": 16, "out_features": 2}}
        ],
        "component_connections": [],
        "evaluation_metrics": ["f1"],
    }

    class _Repo:
        def get_model_design(self, _o, _mid):
            return {
                "id": "md-1",
                "owner_id": "owner-1",
                "project_id": "proj-1",
                "model_name": "InheritedDSNet",
                "framework": "pytorch",
                "dataset_version_id": None,  # null on model_design!
                "methodology_id": "meth-1",
                "review_status": "approved",
                "validation_report": {"valid": True},
                "architecture_spec": spec,
            }

        def get_methodology(self, _o, _mid):
            return {"id": "meth-1", "evaluation_metrics": ["f1"]}

        def get_dataset_version(self, _o, did):
            return {"id": did, "project_id": "proj-1", "storage_uri": f"local://datasets/{did}"}

        def get_dataset_split(self, _o, sid):
            return {"id": sid, "version_id": "dv-ws-99", "status": "approved", "random_seed": 7, "split_assignments": {"train": ["a"], "validation": ["b"], "test": ["c"]}}

        def get_latest_architecture_version(self, _o, _mid):
            return {"id": "arch-1"}

        def create_code_project_with_version(self, *, project_data, version_data, file_entries=None):
            captured["project_data"] = project_data
            captured["files"] = version_data["files_snapshot"]
            return {"code_project": project_data, "version": version_data}

    svc = CodeGenerationService(_Repo(), workspace_manager=CodeWorkspaceProjectManager(tmp_path / "ws"))
    svc.generate_from_approved_model(
        owner_id="owner-1",
        model_design_id="md-1",
        dataset_version_id="dv-ws-99",
        dataset_split_id="sp-ws-88",
    )
    assert captured["project_data"]["dataset_version_id"] == "dv-ws-99"
    cfg = yaml.safe_load(captured["files"]["config.yaml"])
    assert cfg["dataset_version_id"] == "dv-ws-99"
    assert cfg["dataset_split_id"] == "sp-ws-88"
    assert "dv-ws-99" in captured["files"]["src/data/pipeline.py"]
    assert "sp-ws-88" in captured["files"]["src/data/pipeline.py"]
    assert "src/evaluation/validate_runtime.py" in captured["files"]


def test_sandbox_disabled_in_config_rejects_eligibility_and_keeps_worker_idle():
    from dataclasses import replace

    from execution.jobs.worker import ExecutionWorker
    from execution.sandbox.docker_executor import SandboxRuntimeUnavailableError
    from research_core.config import PlatformSettings

    class _DisabledExec:
        def detect_capabilities(self):
            return {
                "overall_available": True,
                "sandbox_enabled_in_config": False,
                "runtime_version": "29.7.2",
                "linux_containers_supported": True,
                "gpu_container_supported": False,
            }

    repo = _make_exec_repo(cp_framework="pytorch", env_framework="torch")
    req = ExecutionRequestConfig(
        environment_id="env-1",
        dataset_version_id="dv-1",
        dataset_split_id="sp-1",
        entry_point="src/training/trainer.py",
        training_config={"execution_type": "training"},
    )
    with pytest.raises(SandboxRuntimeUnavailableError, match="SANDBOX_EXECUTION_ENABLED"):
        validate_execution_eligibility(
            repo=repo,
            owner_id="owner-1",
            code_project_id="cp-1",
            request=req,
            executor=_DisabledExec(),
        )

    base = PlatformSettings.from_env()
    disabled_settings = replace(base, sandbox=replace(base.sandbox, enabled=False))
    transitions: list[dict[str, Any]] = []
    repo.transition_job = lambda job_id, *, to_status, message="", details=None, owner_id=None, fields=None: (
        transitions.append({"job_id": job_id, "to_status": to_status, "message": message, "fields": fields})
        or {"id": job_id, "status": to_status, "error_summary": (fields or {}).get("error_summary", message)}
    )
    repo.append_log_entries = lambda **_k: None
    worker = ExecutionWorker(repository=repo, executor=_DisabledExec(), settings=disabled_settings)
    assert worker.run_once() is None
    result = worker.process_job(
        {
            "id": "job-disabled",
            "owner_id": "owner-1",
            "project_id": "proj-1",
            "status": "queued",
            "resource_policy": {
                "run_as_non_root": True,
                "network_mode": "none",
                "read_only_root_fs": True,
                "code_mount_read_only": True,
                "dataset_mount_read_only": True,
            },
            "execution_config": {
                "environment_id": "env-1",
                "entry_point": "src/training/trainer.py",
                "training_config": {"execution_type": "training"},
            },
        }
    )
    assert result["status"] == "failed"
    assert "SANDBOX_EXECUTION_ENABLED" in (result.get("error_summary") or "")
    assert any(t["to_status"] == "failed" for t in transitions)
