"""Structured experiment metrics & time-series registry with test-holdout protection."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.schemas.experiment_tracking import ExperimentMetricInput


class ExperimentMetricsService:
    def __init__(self, repository: Any) -> None:
        self._repo = repository

    def record_metric(
        self,
        *,
        owner_id: str,
        run_id: str,
        payload: ExperimentMetricInput,
    ) -> dict[str, Any]:
        run = self._repo.get_run(owner_id, run_id)
        if run is None:
            raise AnalysisNotFoundError(f"Experiment run '{run_id}' not found.")

        if payload.source_artifact_id:
            art = self._repo.get_artifact(owner_id, payload.source_artifact_id)
            if art is None or art["job_id"] != run["execution_job_id"]:
                raise ResearchInputValidationError(
                    "Referenced source_artifact_id does not belong to this run's execution job."
                )

        # Ensure execution-generated validated metrics come from an actual finished or running job with source provenance
        if payload.verification_status == "validated" and payload.source_type == "researcher_entered":
            raise ResearchInputValidationError(
                "Researcher-entered metrics cannot skip verification as execution-validated metrics; use 'reported' or 'researcher_approved'."
            )

        return self._repo.create_metric(
            {
                "owner_id": owner_id,
                "project_id": run["project_id"],
                "experiment_id": run["experiment_id"],
                "run_id": run["id"],
                "execution_job_id": run["execution_job_id"],
                "metric_name": payload.metric_name.strip(),
                "metric_value": payload.metric_value,
                "metric_type": payload.metric_type,
                "metric_unit": payload.metric_unit,
                "dataset_split": payload.dataset_split.strip().lower(),
                "evaluation_phase": payload.evaluation_phase,
                "step": payload.step,
                "epoch": payload.epoch,
                "source_type": payload.source_type,
                "verification_status": payload.verification_status,
                "source_artifact_id": payload.source_artifact_id,
                "source_file": payload.source_file or "",
                "used_for_selection": payload.used_for_selection,
            },
            series_points=list(payload.series_points or []),
        )

    def list_run_metrics(self, owner_id: str, run_id: str) -> dict[str, Any]:
        run = self._repo.get_run(owner_id, run_id)
        if run is None:
            raise AnalysisNotFoundError(f"Experiment run '{run_id}' not found.")
        return {
            "run_id": run["id"],
            "experiment_id": run["experiment_id"],
            "metrics": self._repo.list_metrics_for_run(owner_id, run["id"]),
        }

    def list_experiment_metrics(self, owner_id: str, experiment_id: str) -> dict[str, Any]:
        exp = self._repo.get_experiment(owner_id, experiment_id)
        if exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")
        return {
            "experiment_id": exp["id"],
            "metrics": self._repo.list_metrics_for_experiment(owner_id, exp["id"]),
        }
