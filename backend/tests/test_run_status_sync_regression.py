"""Regression tests for stale ExperimentRun status sync and read-only checkpoint_dir fix."""

from __future__ import annotations

import ast
from typing import Any

from research_core.services.code_generation.training_code_generator import generate_training_source
from research_core.services.experiment_tracking.experiment_service import ExperimentService


class _StaleRunRepo:
    def __init__(self) -> None:
        self.synced: list[tuple[str, str]] = []
        self.run = {
            "id": "run-stale-1",
            "experiment_id": "exp-1",
            "execution_job_id": "job-failed-1",
            "status": "queued",
            "run_number": 1,
        }
        self.job = {
            "id": "job-failed-1",
            "status": "failed",
            "exit_code": 1,
            "failure_category": "process_failed",
            "error_summary": "Workload exited with non-zero code 1.",
        }

    def get_experiment(self, owner_id: str, experiment_id: str) -> dict[str, Any]:
        return {"id": experiment_id, "owner_id": owner_id, "name": "ssd"}

    def list_config_versions(self, owner_id: str, experiment_id: str) -> list[dict[str, Any]]:
        return []

    def list_runs_for_experiment(self, owner_id: str, experiment_id: str) -> list[dict[str, Any]]:
        return [dict(self.run)]

    def get_execution_job(self, owner_id: str, job_id: str) -> dict[str, Any] | None:
        return dict(self.job) if job_id == self.job["id"] else None

    def sync_run_from_job(self, run_id: str, job: dict[str, Any]) -> dict[str, Any]:
        self.synced.append((run_id, job["status"]))
        self.run["status"] = job["status"]
        return dict(self.run)


def test_get_experiment_syncs_stale_queued_run_status_from_execution_job() -> None:
    repo = _StaleRunRepo()
    svc = ExperimentService(repo)
    exp = svc.get_experiment("owner-1", "exp-1")
    assert exp["runs"][0]["status"] == "failed"
    assert exp["runs"][0]["execution_job"]["exit_code"] == 1
    assert repo.synced == [("run-stale-1", "failed")]


def test_non_pytorch_generated_trainer_uses_topicdoc_output_dir_not_relative_checkpoints() -> None:
    src, _ = generate_training_source(
        {"model_name": "FallbackNet", "loss_functions": ["cross_entropy"]},
        framework="tensorflow",
        methodology={"hyperparameters": {"lr": 0.001, "epochs": 2, "batch_size": 8}},
    )
    ast.parse(src)
    assert "checkpoint_dir: str = 'checkpoints'" not in src
    assert "TOPICDOC_OUTPUT_DIR" in src
    assert "/ 'checkpoints'" in src
