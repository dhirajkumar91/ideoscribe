"""Bounded Hyperparameter Optimization service queuing approved trials through Phase 7/6."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.schemas.experiment_tracking import ConfigVersionCreateInput, ExperimentRunSubmitInput
from research_core.services.evaluation.optimization.search_strategies import generate_candidate_trials
from research_core.services.evaluation.schemas import (
    OptimizationApprovalInput,
    OptimizationStudyCreateInput,
    SearchParameterSpec,
)


class HyperparameterOptimizationService:
    def __init__(
        self,
        repository: Any,
        *,
        experiment_service: Any,
        run_service: Any,
    ) -> None:
        self._repo = repository
        self._exp_service = experiment_service
        self._run_service = run_service

    def create_study(
        self,
        *,
        owner_id: str,
        experiment_id: str,
        payload: OptimizationStudyCreateInput,
    ) -> dict[str, Any]:
        exp = self._repo.get_experiment(owner_id, experiment_id)
        if exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")
        if exp.get("status") == "archived":
            raise ResearchInputValidationError("Cannot create optimization studies for an archived experiment.")

        base_cfg_ver = self._repo.get_config_version(owner_id, exp["id"], exp["current_config_version_id"])
        if base_cfg_ver is None:
            raise ResearchInputValidationError("Experiment requires a baseline configuration version before HPO.")
        base_epochs = int((base_cfg_ver.get("configuration_json") or {}).get("epoch_count") or 10)

        # Validate per-trial CPU budget stays within study compute ceiling
        est_trial_cpu = int((base_cfg_ver.get("configuration_json") or {}).get("resource_requirements", {}).get("timeout_seconds") or 300)
        max_allowed_by_budget = max(1, payload.compute_budget_cpu_seconds // max(1, est_trial_cpu))
        if payload.trial_budget > max_allowed_by_budget:
            raise ResearchInputValidationError(
                f"Requested trial_budget ({payload.trial_budget}) exceeds compute_budget_cpu_seconds ceiling ({max_allowed_by_budget} trials max)."
            )

        planned = generate_candidate_trials(
            strategy=payload.strategy,
            search_space=payload.search_space,
            budget=payload.trial_budget,
            direction=payload.direction,
            base_epochs=base_epochs,
            seed=payload.seed,
        )

        return self._repo.create_optimization_study(
            study_data={
                "owner_id": owner_id,
                "project_id": exp["project_id"],
                "experiment_id": exp["id"],
                "base_config_version_id": base_cfg_ver["id"],
                "name": payload.name,
                "strategy": payload.strategy,
                "objective_metric": payload.objective_metric.strip().lower(),
                "direction": payload.direction,
                "evaluation_split": payload.evaluation_split.strip().lower(),
                "search_space": [s.model_dump(mode="json") for s in payload.search_space],
                "trial_budget": payload.trial_budget,
                "max_concurrent_trials": payload.max_concurrent_trials,
                "time_budget_seconds": payload.time_budget_seconds,
                "compute_budget_cpu_seconds": payload.compute_budget_cpu_seconds,
                "early_stopping_patience": payload.early_stopping_patience,
                "seed": payload.seed,
                "status": "awaiting_approval",
            },
            planned_trials=[
                {
                    "trial_number": idx + 1,
                    "params": cand["params"],
                    "rung_epoch_limit": cand["rung_epoch_limit"],
                    "bracket": cand["bracket"],
                    "status": "planned",
                }
                for idx, cand in enumerate(planned)
            ],
        )

    def approve_and_submit_trials(
        self,
        *,
        owner_id: str,
        study_id: str,
        payload: OptimizationApprovalInput,
        capabilities: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        study = self._repo.get_optimization_study(owner_id, study_id)
        if study is None:
            raise AnalysisNotFoundError(f"Optimization study '{study_id}' not found.")
        if study["status"] in {"cancelled", "completed"}:
            raise ResearchInputValidationError(f"Cannot submit trials on study in status '{study['status']}'.")
        if not payload.approved_for_execution:
            raise ResearchInputValidationError(
                "Explicit researcher approval (approved_for_execution=True) is required before submitting HPO runs."
            )

        base_cfg_ver = self._repo.get_config_version(owner_id, study["experiment_id"], study["base_config_version_id"])
        if base_cfg_ver is None:
            raise ResearchInputValidationError("Base configuration version for optimization study was not found.")
        base_cfg = dict(base_cfg_ver["configuration_json"])

        planned = [t for t in study["trials"] if t["status"] == "planned"]
        to_launch = planned[: min(payload.max_trials_to_submit, study["max_concurrent_trials"], len(planned))]

        for trial in to_launch:
            params = dict(trial["params"] or {})
            updated_cfg = {**base_cfg, "hyperparameters": {**(base_cfg.get("hyperparameters") or {})}}
            for k, v in params.items():
                if k in {"learning_rate", "batch_size", "epoch_count", "optimizer", "random_seed"}:
                    updated_cfg[k] = v
                else:
                    updated_cfg["hyperparameters"][k] = v
            if trial.get("rung_epoch_limit"):
                updated_cfg["epoch_count"] = int(trial["rung_epoch_limit"])

            cfg_ver = self._exp_service.create_configuration_version(
                owner_id=owner_id,
                experiment_id=study["experiment_id"],
                payload=ConfigVersionCreateInput(
                    configuration=updated_cfg,
                    parent_version_id=base_cfg_ver["id"],
                    change_summary=f"HPO '{study['name']}' ({study['strategy']}) trial #{trial['trial_number']}",
                ),
            )
            run = self._run_service.submit_run(
                owner_id=owner_id,
                experiment_id=study["experiment_id"],
                payload=ExperimentRunSubmitInput(
                    config_version_id=cfg_ver["id"],
                    approved_for_execution=True,
                    gpu_confirmed=payload.gpu_confirmed,
                    notes=f"HPO study {study['id']} trial #{trial['trial_number']}",
                ),
                capabilities=capabilities,
            )
            self._repo.update_optimization_trial(
                trial["id"],
                updates={
                    "config_version_id": cfg_ver["id"],
                    "run_id": run["id"],
                    "execution_job_id": run["execution_job_id"],
                    "status": run["status"],
                },
            )

        self._repo.update_optimization_study_status(study["id"], "running")
        return self.get_study(owner_id, study["id"])

    def cancel_study(self, owner_id: str, study_id: str) -> dict[str, Any]:
        study = self._repo.get_optimization_study(owner_id, study_id)
        if study is None:
            raise AnalysisNotFoundError(f"Optimization study '{study_id}' not found.")
        for trial in study["trials"]:
            if trial.get("run_id") and trial["status"] in {"queued", "preparing", "running"}:
                try:
                    self._run_service.cancel_run(owner_id, trial["run_id"], reason="HPO study cancelled by researcher")
                except Exception:
                    pass
                self._repo.update_optimization_trial(trial["id"], updates={"status": "cancelled"})
            elif trial["status"] == "planned":
                self._repo.update_optimization_trial(trial["id"], updates={"status": "cancelled"})
        self._repo.update_optimization_study_status(study["id"], "cancelled")
        return self.get_study(owner_id, study["id"])

    def get_study(self, owner_id: str, study_id: str) -> dict[str, Any]:
        study = self._repo.get_optimization_study(owner_id, study_id)
        if study is None:
            raise AnalysisNotFoundError(f"Optimization study '{study_id}' not found.")
        # Synchronize run statuses and recorded objective metrics from non-test evaluations
        obj_metric = study["objective_metric"]
        eval_split = study["evaluation_split"]
        for trial in study["trials"]:
            if not trial.get("run_id"):
                continue
            run = self._run_service.get_run(owner_id, trial["run_id"])
            updates: dict[str, Any] = {}
            if run["status"] != trial["status"]:
                updates["status"] = run["status"]
            if trial.get("objective_value") is None:
                evals = self._repo.list_evaluations_for_run(owner_id, trial["run_id"])
                matching_eval = next((e for e in evals if e["split_name"] == eval_split and not e["is_final_test_evaluation"]), None)
                if matching_eval:
                    m_row = next((m for m in matching_eval["metrics"] if m["metric_name"] == obj_metric), None)
                    if m_row is not None:
                        updates["objective_value"] = float(m_row["metric_value"])
            if updates:
                self._repo.update_optimization_trial(trial["id"], updates=updates)
        return self._repo.get_optimization_study(owner_id, study_id)  # refreshed

    def list_trials(self, owner_id: str, study_id: str) -> list[dict[str, Any]]:
        return self.get_study(owner_id, study_id)["trials"]
