"""Regression tests for Stage 5 experiment-plan validation, warning policy, and audit history."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.services.gap_development.service import GapDevelopmentService


class _FakeRepo:
    def __init__(self, ws: dict[str, Any]):
        self.ws = ws
        self.history: list[dict[str, Any]] = []

    def update_workspace_state(
        self,
        _owner_id: str,
        _ws_id: str,
        *,
        current_stage=None,
        stage_statuses_patch=None,
        selected_updates=None,
        history_entry=None,
    ):
        if current_stage:
            self.ws["current_stage"] = current_stage
        if stage_statuses_patch:
            self.ws.setdefault("stage_statuses", {}).update(stage_statuses_patch)
        if selected_updates:
            self.ws.update(selected_updates)
        if history_entry:
            self.history.append(history_entry)
            self.ws.setdefault("stage_history", []).append(history_entry)
        return dict(self.ws)


def _make_svc(
    *,
    ws: dict[str, Any] | None = None,
    dver: dict[str, Any] | None = None,
    split: dict[str, Any] | None = None,
    env: dict[str, Any] | None = None,
    model_design: dict[str, Any] | None = None,
):
    ws_data = ws or {
        "id": "ws-1",
        "owner_id": "owner-1",
        "project_id": "proj-1",
        "current_stage": "experiment_planning",
        "stage_statuses": {"experiment_planning": "in_progress", "implementation": "not_started"},
        "selected_model_design_id": "model-1",
        "stage_history": [],
    }
    bundle = SimpleNamespace(project_id="proj-1", gap_id="gap-1", finalized_snapshot_id="snap-1", snapshot_digest="abc")
    svc = object.__new__(GapDevelopmentService)
    svc.repo = _FakeRepo(ws_data)
    svc._require_eligible_for_workspace = lambda _owner, _ws: (ws_data, bundle)
    svc.dataset_repo = SimpleNamespace(
        get_version=lambda _o, vid: dver if (dver and dver["id"] == vid) else None,
        get_split=lambda _o, sid: split if (split and split["id"] == sid) else None,
    )
    svc.env_repo = SimpleNamespace(
        get=lambda _o, eid: env if (env and env["id"] == eid) else None,
    )
    svc.model_repo = SimpleNamespace(
        get_model_design=lambda _o, mid: model_design if (model_design and model_design["id"] == mid) else None,
    )
    return svc


def _valid_dver(**kw):
    return {"id": "dver-1", "project_id": "proj-1", "version_number": 1, **kw}


def _valid_split(**kw):
    return {
        "id": "split-1",
        "project_id": "proj-1",
        "version_id": "dver-1",
        "name": "speaker_disjoint_v1",
        "status": "approved",
        "leakage_check_passed": True,
        **kw,
    }


def _valid_env(**kw):
    return {
        "id": "env-1",
        "owner_id": "owner-1",
        "project_id": "proj-1",
        "environment_name": "Local Workstation",
        "validation_status": "valid",
        "validation_report": {"warnings": [], "errors": []},
        **kw,
    }


def _valid_model(**kw):
    return {"id": "model-1", "project_id": "proj-1", "review_status": "approved", **kw}


def test_valid_environment_locks_and_unlocks_stage6():
    svc = _make_svc(dver=_valid_dver(), split=_valid_split(), env=_valid_env(), model_design=_valid_model())
    out = svc.save_experiment_plan("owner-1", "ws-1", dataset_version_id="dver-1", dataset_split_id="split-1", environment_id="env-1")
    ws = out["workspace"]
    assert ws["current_stage"] == "implementation"
    assert ws["stage_statuses"]["experiment_planning"] == "completed"
    assert ws["stage_statuses"]["implementation"] == "in_progress"
    entry = svc.repo.history[-1]
    assert entry["action"] == "experiment_plan_saved"
    assert entry["bindings"]["dataset_version_id"] == "dver-1"
    assert entry["bindings"]["dataset_split_id"] == "split-1"
    assert entry["bindings"]["environment_id"] == "env-1"
    assert entry["bindings"]["model_design_id"] == "model-1"


def test_valid_with_warnings_environment_is_allowed_and_records_warning_count():
    env = _valid_env(
        validation_status="valid_with_warnings",
        validation_report={"warnings": [{"code": "system_python_active", "detail": "Outside venv"}], "errors": []},
    )
    svc = _make_svc(dver=_valid_dver(), split=_valid_split(), env=env, model_design=_valid_model())
    out = svc.save_experiment_plan("owner-1", "ws-1", dataset_version_id="dver-1", dataset_split_id="split-1", environment_id="env-1")
    assert out["workspace"]["stage_statuses"]["experiment_planning"] == "completed"
    entry = svc.repo.history[-1]
    assert entry["bindings"]["environment_validation_status"] == "valid_with_warnings"
    assert entry["bindings"]["environment_warning_count"] == 1


def test_invalid_environment_rejected_and_stage6_stays_locked():
    env = _valid_env(
        validation_status="invalid",
        validation_report={"errors": [{"code": "framework_missing", "detail": "torch missing"}]},
    )
    svc = _make_svc(dver=_valid_dver(), split=_valid_split(), env=env, model_design=_valid_model())
    with pytest.raises(ResearchInputValidationError, match="invalid"):
        svc.save_experiment_plan("owner-1", "ws-1", dataset_version_id="dver-1", dataset_split_id="split-1", environment_id="env-1")
    assert svc.repo.ws["current_stage"] == "experiment_planning"
    assert svc.repo.ws["stage_statuses"]["implementation"] == "not_started"


def test_unapproved_split_rejected():
    svc = _make_svc(dver=_valid_dver(), split=_valid_split(status="proposed"), env=_valid_env(), model_design=_valid_model())
    with pytest.raises(ResearchInputValidationError, match="approved"):
        svc.save_experiment_plan("owner-1", "ws-1", dataset_version_id="dver-1", dataset_split_id="split-1", environment_id="env-1")


def test_leakage_failure_split_rejected():
    svc = _make_svc(dver=_valid_dver(), split=_valid_split(leakage_check_passed=False), env=_valid_env(), model_design=_valid_model())
    with pytest.raises(ResearchInputValidationError, match="leakage"):
        svc.save_experiment_plan("owner-1", "ws-1", dataset_version_id="dver-1", dataset_split_id="split-1", environment_id="env-1")


def test_split_from_another_version_rejected():
    svc = _make_svc(dver=_valid_dver(), split=_valid_split(version_id="other-ver"), env=_valid_env(), model_design=_valid_model())
    with pytest.raises(ResearchInputValidationError, match="does not belong"):
        svc.save_experiment_plan("owner-1", "ws-1", dataset_version_id="dver-1", dataset_split_id="split-1", environment_id="env-1")


def test_dataset_from_another_project_rejected():
    svc = _make_svc(dver=_valid_dver(project_id="other-proj"), split=_valid_split(), env=_valid_env(), model_design=_valid_model())
    with pytest.raises(AnalysisNotFoundError, match="Dataset version"):
        svc.save_experiment_plan("owner-1", "ws-1", dataset_version_id="dver-1", dataset_split_id="split-1", environment_id="env-1")


def test_overwriting_existing_plan_records_previous_bindings():
    ws = {
        "id": "ws-1",
        "owner_id": "owner-1",
        "project_id": "proj-1",
        "current_stage": "experiment_planning",
        "stage_statuses": {"experiment_planning": "completed", "implementation": "in_progress"},
        "selected_model_design_id": "model-1",
        "selected_dataset_version_id": "dver-old",
        "selected_dataset_split_id": "split-old",
        "selected_environment_id": "env-old",
        "stage_history": [],
    }
    svc = _make_svc(ws=ws, dver=_valid_dver(), split=_valid_split(), env=_valid_env(), model_design=_valid_model())
    svc.save_experiment_plan("owner-1", "ws-1", dataset_version_id="dver-1", dataset_split_id="split-1", environment_id="env-1")
    entry = svc.repo.history[-1]
    assert entry["action"] == "experiment_plan_updated"
    assert entry["previous_bindings"]["dataset_version_id"] == "dver-old"
    assert entry["bindings"]["dataset_version_id"] == "dver-1"
