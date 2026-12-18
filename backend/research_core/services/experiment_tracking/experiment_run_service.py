"""Experiment Run lifecycle & reproducibility management delegating execution to Phase 6."""

from __future__ import annotations

from typing import Any

from adapters.persistence.postgres_execution import PostgresExecutionRepository
from execution.jobs.job_manager import ExecutionJobManager
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.schemas.experiment_tracking import ExperimentConfigSnapshot, ExperimentRunSubmitInput
from research_core.services.experiment_tracking.reproducibility_service import (
    build_reproducibility_manifest,
    verify_reproducibility_manifest,
)


class ExperimentRunService:
    def __init__(
        self,
        repository: Any,
        *,
        execution_manager: ExecutionJobManager | None = None,
    ) -> None:
        self._repo = repository
        self._exec_manager = execution_manager or ExecutionJobManager(
            repository=PostgresExecutionRepository(session_factory=repository._session_factory)
        )

    def submit_run(
        self,
        *,
        owner_id: str,
        experiment_id: str,
        payload: ExperimentRunSubmitInput,
        capabilities: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        exp = self._repo.get_experiment(owner_id, experiment_id)
        if exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")
        if exp.get("status") == "archived":
            raise ResearchInputValidationError("Cannot submit runs for an archived experiment.")
        if not payload.approved_for_execution:
            raise ResearchInputValidationError(
                "Explicit researcher approval (approved_for_execution=True) is required before submitting an experiment run."
            )

        cfg_ver_id = payload.config_version_id or exp.get("current_config_version_id")
        if not cfg_ver_id:
            raise ResearchInputValidationError("No configuration version selected for this experiment run.")
        cfg_ver = self._repo.get_config_version(owner_id, exp["id"], cfg_ver_id)
        if cfg_ver is None:
            raise AnalysisNotFoundError(f"Configuration version '{cfg_ver_id}' not found.")

        snapshot = ExperimentConfigSnapshot.model_validate(cfg_ver["configuration_json"])
        exec_req = payload.to_execution_request(snapshot)

        # Delegate eligibility checks and queued job creation strictly to Phase 6 ExecutionJobManager
        job = self._exec_manager.submit_job(
            owner_id=owner_id,
            code_project_id=snapshot.code_project_id,
            request=exec_req,
            capabilities=capabilities,
        )

        run = self._repo.create_run(
            {
                "owner_id": owner_id,
                "project_id": exp["project_id"],
                "experiment_id": exp["id"],
                "config_version_id": cfg_ver["id"],
                "execution_job_id": job["id"],
                "code_generation_version_id": snapshot.code_generation_version_id,
                "architecture_version_id": snapshot.architecture_version_id,
                "dataset_version_id": snapshot.dataset_version_id,
                "dataset_split_id": snapshot.dataset_split_id,
                "environment_id": snapshot.environment_id,
                "execution_config": job["execution_config"],
                "notes": payload.notes,
                "status": job["status"],
            }
        )
        self._capture_or_refresh_manifest(owner_id=owner_id, exp=exp, cfg_ver=cfg_ver, run=run, job=job)
        return self.get_run(owner_id, run["id"])

    def _capture_or_refresh_manifest(
        self,
        *,
        owner_id: str,
        exp: dict[str, Any],
        cfg_ver: dict[str, Any],
        run: dict[str, Any],
        job: dict[str, Any],
    ) -> dict[str, Any]:
        cfg = cfg_ver["configuration_json"]
        code_ver = self._repo.get_code_version(owner_id, cfg["code_project_id"], version_id=cfg["code_generation_version_id"])
        dver = self._repo.get_dataset_version(owner_id, cfg["dataset_version_id"])
        split = self._repo.get_dataset_split(owner_id, cfg["dataset_split_id"])
        env = self._repo.get_environment(owner_id, cfg["environment_id"])
        artifacts = self._repo.list_artifacts_for_job(owner_id, job["id"])
        metrics = self._repo.list_metrics_for_run(owner_id, run["id"])

        built = build_reproducibility_manifest(
            experiment=exp,
            config_version=cfg_ver,
            run=run,
            execution_job=job,
            code_version=code_ver,
            dataset_version=dver,
            dataset_split=split,
            environment=env,
            artifacts=artifacts,
            metrics=metrics,
        )
        return self._repo.upsert_reproducibility_manifest(
            {
                "owner_id": owner_id,
                "project_id": exp["project_id"],
                "experiment_id": exp["id"],
                "run_id": run["id"],
                "config_version_id": cfg_ver["id"],
                "fingerprint_sha256": built["fingerprint_sha256"],
                "manifest_json": built["manifest"],
                "dimensions": built["dimensions"],
                "missing_fields": built["missing_fields"],
                "limitations": built["limitations"],
            }
        )

    def get_run(self, owner_id: str, run_id: str) -> dict[str, Any]:
        run = self._repo.get_run(owner_id, run_id)
        if run is None:
            raise AnalysisNotFoundError(f"Experiment run '{run_id}' not found.")
        job = self._repo.get_execution_job(owner_id, run["execution_job_id"])
        if job and job["status"] != run["status"]:
            run = self._repo.sync_run_from_job(run["id"], job)
        return {**run, "execution_job": job}

    def list_runs(self, owner_id: str, experiment_id: str) -> list[dict[str, Any]]:
        exp = self._repo.get_experiment(owner_id, experiment_id)
        if exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")
        runs = self._repo.list_runs_for_experiment(owner_id, exp["id"])
        enriched = []
        for run in runs:
            job = self._repo.get_execution_job(owner_id, run["execution_job_id"])
            if job and job["status"] != run["status"]:
                run = self._repo.sync_run_from_job(run["id"], job)
            enriched.append({**run, "execution_job": job})
        return enriched

    def cancel_run(self, owner_id: str, run_id: str, *, reason: str = "Cancelled by researcher") -> dict[str, Any]:
        run = self._repo.get_run(owner_id, run_id)
        if run is None:
            raise AnalysisNotFoundError(f"Experiment run '{run_id}' not found.")
        job = self._exec_manager.cancel_job(owner_id, run["execution_job_id"], reason=reason)
        synced = self._repo.sync_run_from_job(run["id"], job)
        return {**synced, "execution_job": job}

    def retry_run(
        self,
        *,
        owner_id: str,
        run_id: str,
        gpu_confirmed: bool | None = None,
        capabilities: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        prior = self.get_run(owner_id, run_id)
        new_job = self._exec_manager.retry_job(
            owner_id,
            prior["execution_job_id"],
            gpu_confirmed=gpu_confirmed,
            capabilities=capabilities,
        )
        new_run = self._repo.create_run(
            {
                "owner_id": owner_id,
                "project_id": prior["project_id"],
                "experiment_id": prior["experiment_id"],
                "config_version_id": prior["config_version_id"],
                "execution_job_id": new_job["id"],
                "retried_from_run_id": prior["id"],
                "code_generation_version_id": prior["code_generation_version_id"],
                "architecture_version_id": prior["architecture_version_id"],
                "dataset_version_id": prior["dataset_version_id"],
                "dataset_split_id": prior["dataset_split_id"],
                "environment_id": prior["environment_id"],
                "execution_config": new_job["execution_config"],
                "notes": f"Retry of run #{prior['run_number']}",
                "status": new_job["status"],
            }
        )
        exp = self._repo.get_experiment(owner_id, prior["experiment_id"])
        cfg_ver = self._repo.get_config_version(owner_id, prior["experiment_id"], prior["config_version_id"])
        if exp and cfg_ver:
            self._capture_or_refresh_manifest(owner_id=owner_id, exp=exp, cfg_ver=cfg_ver, run=new_run, job=new_job)
        return self.get_run(owner_id, new_run["id"])

    def get_reproducibility(self, owner_id: str, run_id: str) -> dict[str, Any]:
        run_full = self.get_run(owner_id, run_id)
        exp = self._repo.get_experiment(owner_id, run_full["experiment_id"])
        cfg_ver = self._repo.get_config_version(owner_id, run_full["experiment_id"], run_full["config_version_id"])
        if not exp or not cfg_ver or not run_full.get("execution_job"):
            raise AnalysisNotFoundError("Reproducibility dependencies missing for run.")
        return self._capture_or_refresh_manifest(
            owner_id=owner_id,
            exp=exp,
            cfg_ver=cfg_ver,
            run=run_full,
            job=run_full["execution_job"],
        )

    def verify_reproducibility(self, owner_id: str, run_id: str) -> dict[str, Any]:
        run_full = self.get_run(owner_id, run_id)
        stored = self._repo.get_reproducibility_manifest(owner_id, run_full["id"])
        if stored is None:
            stored = self.get_reproducibility(owner_id, run_id)
        cfg_ver = self._repo.get_config_version(owner_id, run_full["experiment_id"], run_full["config_version_id"])
        cfg = (cfg_ver or {}).get("configuration_json") or {}
        code_ver = (
            self._repo.get_code_version(owner_id, cfg["code_project_id"], version_id=cfg["code_generation_version_id"])
            if cfg.get("code_project_id") and cfg.get("code_generation_version_id")
            else None
        )
        dver = self._repo.get_dataset_version(owner_id, cfg["dataset_version_id"]) if cfg.get("dataset_version_id") else None
        artifacts = self._repo.list_artifacts_for_job(owner_id, run_full["execution_job_id"])
        return verify_reproducibility_manifest(
            stored_manifest_record=stored,
            live_config_version=cfg_ver,
            live_code_version=code_ver,
            live_dataset_version=dver,
            live_artifacts=artifacts,
        )
