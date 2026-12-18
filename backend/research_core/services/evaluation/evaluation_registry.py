"""Unified Phase 8 Evaluation, Statistical Analysis & Optimization composition root."""

from __future__ import annotations

from typing import Any

from execution.jobs.job_manager import ExecutionJobManager
from research_core.services.evaluation.ablation import AblationAnalysisService
from research_core.services.evaluation.comparison import BaselineComparisonService
from research_core.services.evaluation.error_analysis import ErrorAnalysisService
from research_core.services.evaluation.evaluation_service import EvaluationService
from research_core.services.evaluation.metrics.registry import MetricRegistry, create_default_metric_registry
from research_core.services.evaluation.optimization import (
    HyperparameterOptimizationService,
    ModelOptimizationProposalService,
)
from research_core.services.evaluation.reports import EvaluationReportService
from research_core.services.evaluation.robustness import RobustnessEvaluationService
from research_core.services.evaluation.statistical import StatisticalAnalysisService
from research_core.services.experiment_tracking import ExperimentRunService, ExperimentService
from research_core.storage.base import ExperimentArtifactStore


class EvaluationRegistry:
    """Single clean facade wiring all Phase 8 subsystems onto shared repositories & Phase 6/7 managers."""

    def __init__(
        self,
        repository: Any,
        *,
        experiment_repository: Any | None = None,
        execution_manager: ExecutionJobManager | None = None,
        metric_registry: MetricRegistry | None = None,
        artifact_store: ExperimentArtifactStore | None = None,
    ) -> None:
        self.repository = repository
        self.metric_registry = metric_registry or create_default_metric_registry()
        exp_repo = experiment_repository or repository
        self.evaluations = EvaluationService(
            repository,
            metric_registry=self.metric_registry,
            artifact_store=artifact_store,
            execution_manager=execution_manager,
        )
        self.comparisons = BaselineComparisonService(repository)
        self.statistics = StatisticalAnalysisService(repository, artifact_store=artifact_store)
        self.ablations = AblationAnalysisService(repository)
        self.errors = ErrorAnalysisService(repository, artifact_store=artifact_store)
        self.robustness = RobustnessEvaluationService(
            repository,
            metric_registry=self.metric_registry,
            artifact_store=artifact_store,
        )
        exp_service = ExperimentService(exp_repo)
        run_service = ExperimentRunService(exp_repo, execution_manager=execution_manager)
        self.hpo = HyperparameterOptimizationService(
            repository,
            experiment_service=exp_service,
            run_service=run_service,
        )
        self.proposals = ModelOptimizationProposalService(repository, experiment_service=exp_service)
        self.reports = EvaluationReportService(repository, artifact_store=artifact_store)
