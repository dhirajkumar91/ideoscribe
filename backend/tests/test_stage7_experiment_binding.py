"""Regression tests for Stage 7 experiment binding, version matching & canonical framework checks."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from research_core.exceptions import ResearchInputValidationError
from research_core.schemas.experiment_tracking import ExperimentConfigSnapshot
from research_core.services.experiment_tracking.experiment_validator import validate_experiment_references


def _make_repo(
    *,
    code_project_status: str = "approved",
    code_project_exists: bool = True,
    code_project_fw: str = "pytorch",
    env_fw: str = "torch",
    version_approved: bool = True,
    version_valid: bool = True,
    version_project_owner: str = "cp-new",
    version_exists: bool = True,
):
    versions = {}
    if version_exists:
        versions["cv-new"] = {
            "id": "cv-new",
            "code_project_id": version_project_owner,
            "project_id": "proj-1",
            "status": "committed" if version_approved else "proposed",
            "is_approved": version_approved,
            "files_snapshot": {"src/training/trainer.py": "print('ok')\n"},
            "validation_report": {"valid": version_valid, "errors": [] if version_valid else [{"code": "syntax"}]},
        }

    def _get_cp(_owner: str, cid: str) -> dict[str, Any] | None:
        if not code_project_exists:
            return None
        return {
            "id": cid,
            "project_id": "proj-1",
            "model_design_id": "md-1",
            "framework": code_project_fw,
            "review_status": code_project_status,
        }

    def _get_cv(_owner: str, cpid: str, *, version_id: str) -> dict[str, Any] | None:
        v = versions.get(version_id)
        if v and v["code_project_id"] == cpid:
            return v
        return None

    return SimpleNamespace(
        resolve_project=lambda _o, _p: {"id": "proj-1"},
        get_hypothesis=lambda _o, hid: {"id": hid, "project_id": "proj-1", "status": "approved"},
        get_solution_design=lambda _o, sid: {"id": sid, "project_id": "proj-1", "hypothesis_id": "hyp-1", "status": "approved"},
        get_methodology=lambda _o, mid: {"id": mid, "project_id": "proj-1", "solution_design_id": "sol-1", "version": 1},
        get_model_design=lambda _o, did: {"id": did, "project_id": "proj-1", "framework": code_project_fw, "review_status": "approved"},
        get_architecture_version=lambda _o, aid: {"id": aid, "project_id": "proj-1", "model_design_id": "md-1", "is_locked": True, "review_status": "approved"},
        get_code_project=_get_cp,
        get_code_version=_get_cv,
        get_code_version_by_id=lambda _o, vid: versions.get(vid),
        get_dataset_version=lambda _o, did: {"id": did, "project_id": "proj-1", "is_locked": True},
        get_dataset_split=lambda _o, sid: {"id": sid, "project_id": "proj-1", "version_id": "dv-1", "status": "approved", "leakage_check_passed": True},
        get_environment=lambda _o, eid: {"id": eid, "project_id": "proj-1", "framework": env_fw, "is_active": True, "validation_status": "valid_with_warnings"},
    )


def _cfg(**overrides: Any) -> ExperimentConfigSnapshot:
    base = {
        "hypothesis_id": "hyp-1",
        "solution_design_id": "sol-1",
        "methodology_id": "meth-1",
        "model_design_id": "md-1",
        "architecture_version_id": "av-1",
        "code_project_id": "cp-new",
        "code_generation_version_id": "cv-new",
        "dataset_version_id": "dv-1",
        "dataset_split_id": "sp-1",
        "environment_id": "env-1",
        "framework": "pytorch",
    }
    base.update(overrides)
    return ExperimentConfigSnapshot(**base)


def test_matching_pair_and_torch_pytorch_accepted() -> None:
    repo = _make_repo(code_project_fw="pytorch", env_fw="torch")
    res = validate_experiment_references(repo=repo, owner_id="u1", project_id="proj-1", config=_cfg())
    assert res["code_project"]["id"] == "cp-new"
    assert res["code_version"]["id"] == "cv-new"


def test_mismatched_project_and_version_rejected_distinctly() -> None:
    repo = _make_repo(version_project_owner="cp-other")
    with pytest.raises(ResearchInputValidationError, match="does not belong to code project 'cp-new'"):
        validate_experiment_references(repo=repo, owner_id="u1", project_id="proj-1", config=_cfg(code_project_id="cp-new", code_generation_version_id="cv-new"))


def test_missing_code_project_and_version_distinct_errors() -> None:
    with pytest.raises(ResearchInputValidationError, match="was not found"):
        validate_experiment_references(repo=_make_repo(code_project_exists=False), owner_id="u1", project_id="proj-1", config=_cfg())
    with pytest.raises(ResearchInputValidationError, match="must be approved"):
        validate_experiment_references(repo=_make_repo(code_project_status="proposed"), owner_id="u1", project_id="proj-1", config=_cfg())
    with pytest.raises(ResearchInputValidationError, match="does not exist in this project"):
        validate_experiment_references(repo=_make_repo(version_exists=False), owner_id="u1", project_id="proj-1", config=_cfg())


def test_unapproved_or_invalid_version_rejected() -> None:
    with pytest.raises(ResearchInputValidationError, match="explicitly approved"):
        validate_experiment_references(repo=_make_repo(version_approved=False), owner_id="u1", project_id="proj-1", config=_cfg())
    with pytest.raises(ResearchInputValidationError, match="failed static validation"):
        validate_experiment_references(repo=_make_repo(version_valid=False), owner_id="u1", project_id="proj-1", config=_cfg())


@pytest.mark.parametrize("env_fw", ["tensorflow", "jax"])
def test_incompatible_frameworks_still_rejected(env_fw: str) -> None:
    repo = _make_repo(code_project_fw="pytorch", env_fw=env_fw)
    with pytest.raises(ResearchInputValidationError, match="incompatible"):
        validate_experiment_references(repo=repo, owner_id="u1", project_id="proj-1", config=_cfg())


def test_run_submit_contract_stays_strict_and_derives_execution_type_from_snapshot() -> None:
    from pydantic import ValidationError
    from research_core.schemas.experiment_tracking import ExperimentRunSubmitInput

    # Top-level execution_type remains forbidden
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ExperimentRunSubmitInput(config_version_id="cfg-1", approved_for_execution=True, execution_type="training")

    # approved_for_execution still defaults to False
    default_req = ExperimentRunSubmitInput(config_version_id="cfg-1")
    assert default_req.approved_for_execution is False

    # Normal training snapshot preserves default execution_config
    approved_req = ExperimentRunSubmitInput(
        config_version_id="cfg-1",
        approved_for_execution=True,
        gpu_confirmed=False,
        notes="Baseline run",
    )
    train_exec = approved_req.to_execution_request(_cfg(training_config={}))
    assert train_exec.entry_point == "src/training/trainer.py"
    assert train_exec.training_config == {}

    # Snapshot with explicit synthetic execution_type preserves it
    synth_exec = approved_req.to_execution_request(
        _cfg(entry_point="src/evaluation/validate_runtime.py", training_config={"execution_type": "synthetic"})
    )
    assert synth_exec.training_config.get("execution_type") == "synthetic"
