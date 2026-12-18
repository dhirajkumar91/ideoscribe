"""Unified Phase 7 Experiment Tracking registry facade."""

from __future__ import annotations

from typing import Any

from execution.jobs.job_manager import ExecutionJobManager
from research_core.services.experiment_tracking.experiment_artifact_service import ExperimentArtifactService
from research_core.services.experiment_tracking.experiment_lineage import ExperimentLineageService
from research_core.services.experiment_tracking.experiment_metrics import ExperimentMetricsService
from research_core.services.experiment_tracking.experiment_run_service import ExperimentRunService
from research_core.services.experiment_tracking.experiment_service import ExperimentService


class ExperimentRegistry:
    """Cohesive composition root for experiments, versions, runs, metrics, artifacts, lineage, and comparison."""

    def __init__(
        self,
        repository: Any,
        *,
        execution_manager: ExecutionJobManager | None = None,
    ) -> None:
        self.repository = repository
        self.experiments = ExperimentService(repository)
        self.runs = ExperimentRunService(repository, execution_manager=execution_manager)
        self.metrics = ExperimentMetricsService(repository)
        self.artifacts = ExperimentArtifactService(repository)
        self.lineage = ExperimentLineageService(repository)
