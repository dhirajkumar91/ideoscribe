"""Owner-scoped PostgreSQL repository for Phase 8 Evaluation, Statistical, Ablation, Error, Robustness & HPO."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import asc, desc, select

from adapters.persistence.postgres_experiment_tracking import (
    PostgresExperimentTrackingRepository,
    _maybe_uuid,
    _uuid,
)
from database.models.research_execution import ExecutionArtifact
from database.models.evaluation import (
    AblationStudy,
    AblationVariant,
    ErrorAnalysisReport,
    EvaluationMetricResult,
    EvaluationReport,
    ModelEvaluation,
    ModelOptimizationProposal,
    OptimizationStudy,
    OptimizationTrial,
    RobustnessEvaluation,
    StatisticalAnalysisReport,
)


def _eval_payload(row: ModelEvaluation, metrics: list[EvaluationMetricResult]) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "experiment_id": str(row.experiment_id),
        "run_id": str(row.run_id),
        "execution_job_id": str(row.execution_job_id),
        "code_generation_version_id": str(row.code_generation_version_id),
        "architecture_version_id": str(row.architecture_version_id),
        "dataset_version_id": str(row.dataset_version_id),
        "dataset_split_id": str(row.dataset_split_id),
        "split_name": row.split_name,
        "task_type": row.task_type,
        "domain_id": row.domain_id,
        "is_final_test_evaluation": bool(row.is_final_test_evaluation),
        "sample_count": int(row.sample_count),
        "source_prediction_artifact_id": str(row.source_prediction_artifact_id) if row.source_prediction_artifact_id else None,
        "per_sample_storage_uri": row.per_sample_storage_uri,
        "per_sample_sha256": row.per_sample_sha256,
        "evaluation_protocol": dict(row.evaluation_protocol or {}),
        "reproducibility_fingerprint": row.reproducibility_fingerprint,
        "verification_status": row.verification_status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "metrics": [
            {
                "id": str(m.id),
                "metric_name": m.metric_name,
                "metric_value": float(m.metric_value),
                "unit": m.unit,
                "definition_version": m.definition_version,
                "aggregation_method": m.aggregation_method,
                "higher_is_better": bool(m.higher_is_better),
                "sample_count": int(m.sample_count),
                "details": dict(m.details or {}),
            }
            for m in metrics
        ],
    }


def _stat_payload(row: StatisticalAnalysisReport) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "candidate_evaluation_id": str(row.candidate_evaluation_id),
        "baseline_evaluation_id": str(row.baseline_evaluation_id),
        "metric_name": row.metric_name,
        "test_method": row.test_method,
        "null_hypothesis": row.null_hypothesis,
        "alternative_hypothesis": row.alternative_hypothesis,
        "alpha": float(row.alpha),
        "paired": bool(row.paired),
        "sample_count": int(row.sample_count),
        "degrees_of_freedom": row.degrees_of_freedom,
        "test_statistic": row.test_statistic,
        "p_value": row.p_value,
        "adjusted_p_value": row.adjusted_p_value,
        "multiple_testing_correction": row.multiple_testing_correction,
        "statistically_significant": bool(row.statistically_significant),
        "confidence_interval": dict(row.confidence_interval or {}),
        "candidate_ci": dict(row.candidate_ci or {}),
        "effect_size": dict(row.effect_size or {}),
        "assumptions": list(row.assumptions or []),
        "limitations": list(row.limitations or []),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _ablation_payload(study: AblationStudy, variants: list[AblationVariant]) -> dict[str, Any]:
    return {
        "id": str(study.id),
        "owner_id": study.owner_id,
        "project_id": str(study.project_id),
        "experiment_id": str(study.experiment_id),
        "name": study.name,
        "description": study.description,
        "baseline_run_id": str(study.baseline_run_id),
        "baseline_architecture_version_id": str(study.baseline_architecture_version_id),
        "baseline_evaluation_id": str(study.baseline_evaluation_id) if study.baseline_evaluation_id else None,
        "target_metric": study.target_metric,
        "baseline_metric_value": study.baseline_metric_value,
        "controlled_conditions": bool(study.controlled_conditions),
        "warnings": list(study.warnings or []),
        "created_at": study.created_at.isoformat() if study.created_at else None,
        "variants": [
            {
                "id": str(v.id),
                "variant_name": v.variant_name,
                "experiment_id": str(v.experiment_id),
                "run_id": str(v.run_id),
                "evaluation_id": str(v.evaluation_id) if v.evaluation_id else None,
                "architecture_version_id": str(v.architecture_version_id),
                "removed_components": list(v.removed_components or []),
                "modified_components": list(v.modified_components or []),
                "target_metric_value": v.target_metric_value,
                "delta_vs_baseline": v.delta_vs_baseline,
                "controlled_comparison": bool(v.controlled_comparison),
                "confounders": list(v.confounders or []),
            }
            for v in variants
        ],
    }


def _error_payload(row: ErrorAnalysisReport) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "evaluation_id": str(row.evaluation_id),
        "run_id": str(row.run_id),
        "source_prediction_artifact_id": str(row.source_prediction_artifact_id),
        "group_by_field": row.group_by_field,
        "summary_json": dict(row.summary_json or {}),
        "examples": list(row.examples or []),
        "researcher_annotations": dict(row.researcher_annotations or {}),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _robustness_payload(row: RobustnessEvaluation) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "experiment_id": str(row.experiment_id),
        "run_id": str(row.run_id),
        "baseline_evaluation_id": str(row.baseline_evaluation_id),
        "original_dataset_version_id": str(row.original_dataset_version_id),
        "domain_id": row.domain_id,
        "transformation_id": row.transformation_id,
        "transformation_parameters": dict(row.transformation_parameters or {}),
        "transformation_sha256": row.transformation_sha256,
        "severity_level": float(row.severity_level),
        "random_seed": int(row.random_seed),
        "perturbed_predictions_artifact_id": str(row.perturbed_predictions_artifact_id),
        "baseline_metrics": dict(row.baseline_metrics or {}),
        "perturbed_metrics": dict(row.perturbed_metrics or {}),
        "degradation_deltas": dict(row.degradation_deltas or {}),
        "original_dataset_mutated": bool(row.original_dataset_mutated),
        "notes": row.notes,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _opt_study_payload(study: OptimizationStudy, trials: list[OptimizationTrial]) -> dict[str, Any]:
    return {
        "id": str(study.id),
        "owner_id": study.owner_id,
        "project_id": str(study.project_id),
        "experiment_id": str(study.experiment_id),
        "base_config_version_id": str(study.base_config_version_id),
        "name": study.name,
        "strategy": study.strategy,
        "objective_metric": study.objective_metric,
        "direction": study.direction,
        "evaluation_split": study.evaluation_split,
        "search_space": list(study.search_space or []),
        "trial_budget": int(study.trial_budget),
        "max_concurrent_trials": int(study.max_concurrent_trials),
        "time_budget_seconds": int(study.time_budget_seconds),
        "compute_budget_cpu_seconds": int(study.compute_budget_cpu_seconds),
        "early_stopping_patience": int(study.early_stopping_patience),
        "seed": int(study.seed),
        "status": study.status,
        "created_at": study.created_at.isoformat() if study.created_at else None,
        "trials": [
            {
                "id": str(t.id),
                "trial_number": int(t.trial_number),
                "config_version_id": str(t.config_version_id) if t.config_version_id else None,
                "run_id": str(t.run_id) if t.run_id else None,
                "execution_job_id": str(t.execution_job_id) if t.execution_job_id else None,
                "params": dict(t.params or {}),
                "rung_epoch_limit": int(t.rung_epoch_limit),
                "bracket": int(t.bracket),
                "objective_value": t.objective_value,
                "status": t.status,
            }
            for t in trials
        ],
    }


def _proposal_payload(row: ModelOptimizationProposal) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "evaluation_id": str(row.evaluation_id),
        "experiment_id": str(row.experiment_id),
        "run_id": str(row.run_id),
        "architecture_version_id": str(row.architecture_version_id),
        "category": row.category,
        "title": row.title,
        "origin": row.origin,
        "proposed_change": dict(row.proposed_change or {}),
        "observed_evidence": dict(row.observed_evidence or {}),
        "expected_effect_hypothesis": row.expected_effect_hypothesis,
        "reasoning": row.reasoning,
        "estimated_resource_implications": dict(row.estimated_resource_implications or {}),
        "validation_plan": row.validation_plan,
        "risks": list(row.risks or []),
        "approval_status": row.approval_status,
        "review_notes": row.review_notes,
        "resulting_config_version_id": str(row.resulting_config_version_id) if row.resulting_config_version_id else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


class PostgresEvaluationRepository(PostgresExperimentTrackingRepository):
    """Extends Phase 7 repository with Phase 8 evaluation, statistics, ablation, HPO, and report persistence."""

    # ---- Evaluations ----
    def create_evaluation_with_metrics(
        self,
        *,
        evaluation_data: dict[str, Any],
        metrics: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                ev = ModelEvaluation(
                    id=_uuid(evaluation_data["id"]),
                    owner_id=evaluation_data["owner_id"],
                    project_id=_uuid(evaluation_data["project_id"]),
                    experiment_id=_uuid(evaluation_data["experiment_id"]),
                    run_id=_uuid(evaluation_data["run_id"]),
                    execution_job_id=_uuid(evaluation_data["execution_job_id"]),
                    code_generation_version_id=_uuid(evaluation_data["code_generation_version_id"]),
                    architecture_version_id=_uuid(evaluation_data["architecture_version_id"]),
                    dataset_version_id=_uuid(evaluation_data["dataset_version_id"]),
                    dataset_split_id=_uuid(evaluation_data["dataset_split_id"]),
                    split_name=evaluation_data["split_name"],
                    task_type=evaluation_data["task_type"],
                    domain_id=evaluation_data["domain_id"],
                    is_final_test_evaluation=bool(evaluation_data["is_final_test_evaluation"]),
                    sample_count=int(evaluation_data["sample_count"]),
                    source_prediction_artifact_id=_maybe_uuid(evaluation_data.get("source_prediction_artifact_id")),
                    per_sample_storage_uri=evaluation_data.get("per_sample_storage_uri") or "",
                    per_sample_sha256=evaluation_data.get("per_sample_sha256") or "",
                    evaluation_protocol=dict(evaluation_data.get("evaluation_protocol") or {}),
                    reproducibility_fingerprint=evaluation_data.get("reproducibility_fingerprint") or "",
                    verification_status=evaluation_data.get("verification_status") or "verified",
                )
                session.add(ev)
                session.flush()
                metric_rows: list[EvaluationMetricResult] = []
                for m in metrics:
                    mr = EvaluationMetricResult(
                        evaluation_id=ev.id,
                        owner_id=ev.owner_id,
                        metric_name=m["metric_name"],
                        metric_value=float(m["metric_value"]),
                        unit=m.get("unit") or "",
                        definition_version=m["definition_version"],
                        aggregation_method=m.get("aggregation_method") or "dataset",
                        higher_is_better=bool(m.get("higher_is_better", True)),
                        sample_count=int(m["sample_count"]),
                        details=dict(m.get("details") or {}),
                    )
                    session.add(mr)
                    metric_rows.append(mr)
                session.flush()
                return _eval_payload(ev, metric_rows)

    def get_evaluation(self, owner_id: str, evaluation_id: str) -> dict[str, Any] | None:
        eid = _maybe_uuid(evaluation_id)
        if eid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ModelEvaluation).where(ModelEvaluation.owner_id == owner_id, ModelEvaluation.id == eid))
            if row is None:
                return None
            metrics = session.scalars(select(EvaluationMetricResult).where(EvaluationMetricResult.evaluation_id == row.id)).all()
            return _eval_payload(row, list(metrics))

    def list_evaluations_for_run(self, owner_id: str, run_id: str) -> list[dict[str, Any]]:
        rid = _maybe_uuid(run_id)
        if rid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(ModelEvaluation)
                .where(ModelEvaluation.owner_id == owner_id, ModelEvaluation.run_id == rid)
                .order_by(desc(ModelEvaluation.created_at))
            ).all()
            out = []
            for r in rows:
                metrics = session.scalars(select(EvaluationMetricResult).where(EvaluationMetricResult.evaluation_id == r.id)).all()
                out.append(_eval_payload(r, list(metrics)))
            return out

    # ---- Statistical Analysis ----
    def create_statistical_report(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = StatisticalAnalysisReport(
                    owner_id=data["owner_id"],
                    project_id=_uuid(data["project_id"]),
                    candidate_evaluation_id=_uuid(data["candidate_evaluation_id"]),
                    baseline_evaluation_id=_uuid(data["baseline_evaluation_id"]),
                    metric_name=data["metric_name"],
                    test_method=data["test_method"],
                    null_hypothesis=data["null_hypothesis"],
                    alternative_hypothesis=data["alternative_hypothesis"],
                    alpha=float(data["alpha"]),
                    paired=bool(data["paired"]),
                    sample_count=int(data["sample_count"]),
                    degrees_of_freedom=data.get("degrees_of_freedom"),
                    test_statistic=data.get("test_statistic"),
                    p_value=data.get("p_value"),
                    adjusted_p_value=data.get("adjusted_p_value"),
                    multiple_testing_correction=data["multiple_testing_correction"],
                    statistically_significant=bool(data["statistically_significant"]),
                    confidence_interval=dict(data["confidence_interval"]),
                    candidate_ci=dict(data["candidate_ci"]),
                    effect_size=dict(data["effect_size"]),
                    assumptions=list(data["assumptions"]),
                    limitations=list(data["limitations"]),
                )
                session.add(row)
                session.flush()
                return _stat_payload(row)

    def get_statistical_report(self, owner_id: str, analysis_id: str) -> dict[str, Any] | None:
        aid = _maybe_uuid(analysis_id)
        if aid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(StatisticalAnalysisReport).where(StatisticalAnalysisReport.owner_id == owner_id, StatisticalAnalysisReport.id == aid))
            return _stat_payload(row) if row else None

    def list_statistical_reports_for_eval(self, owner_id: str, evaluation_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(StatisticalAnalysisReport)
                .where(StatisticalAnalysisReport.owner_id == owner_id, StatisticalAnalysisReport.candidate_evaluation_id == _uuid(evaluation_id))
                .order_by(desc(StatisticalAnalysisReport.created_at))
            ).all()
            return [_stat_payload(r) for r in rows]

    # ---- Ablation Studies ----
    def create_ablation_study(self, *, study_data: dict[str, Any], variants: list[dict[str, Any]]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                study = AblationStudy(
                    owner_id=study_data["owner_id"],
                    project_id=_uuid(study_data["project_id"]),
                    experiment_id=_uuid(study_data["experiment_id"]),
                    name=study_data["name"],
                    description=study_data["description"],
                    baseline_run_id=_uuid(study_data["baseline_run_id"]),
                    baseline_architecture_version_id=_uuid(study_data["baseline_architecture_version_id"]),
                    baseline_evaluation_id=_maybe_uuid(study_data.get("baseline_evaluation_id")),
                    target_metric=study_data["target_metric"],
                    baseline_metric_value=study_data.get("baseline_metric_value"),
                    controlled_conditions=bool(study_data["controlled_conditions"]),
                    warnings=list(study_data["warnings"]),
                )
                session.add(study)
                session.flush()
                vrows: list[AblationVariant] = []
                for v in variants:
                    vr = AblationVariant(
                        study_id=study.id,
                        experiment_id=_uuid(v["experiment_id"]),
                        run_id=_uuid(v["run_id"]),
                        evaluation_id=_maybe_uuid(v.get("evaluation_id")),
                        architecture_version_id=_uuid(v["architecture_version_id"]),
                        owner_id=study.owner_id,
                        variant_name=v["variant_name"],
                        removed_components=list(v["removed_components"]),
                        modified_components=list(v["modified_components"]),
                        target_metric_value=v.get("target_metric_value"),
                        delta_vs_baseline=v.get("delta_vs_baseline"),
                        controlled_comparison=bool(v["controlled_comparison"]),
                        confounders=list(v["confounders"]),
                    )
                    session.add(vr)
                    vrows.append(vr)
                session.flush()
                return _ablation_payload(study, vrows)

    def get_ablation_study(self, owner_id: str, study_id: str) -> dict[str, Any] | None:
        sid = _maybe_uuid(study_id)
        if sid is None:
            return None
        with self._session_factory() as session:
            study = session.scalar(select(AblationStudy).where(AblationStudy.owner_id == owner_id, AblationStudy.id == sid))
            if study is None:
                return None
            variants = session.scalars(select(AblationVariant).where(AblationVariant.study_id == study.id)).all()
            return _ablation_payload(study, list(variants))

    def list_ablation_studies(self, owner_id: str, experiment_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            studies = session.scalars(
                select(AblationStudy)
                .where(AblationStudy.owner_id == owner_id, AblationStudy.experiment_id == _uuid(experiment_id))
                .order_by(desc(AblationStudy.created_at))
            ).all()
            out = []
            for st in studies:
                variants = session.scalars(select(AblationVariant).where(AblationVariant.study_id == st.id)).all()
                out.append(_ablation_payload(st, list(variants)))
            return out

    # ---- Error Analysis & Robustness ----
    def create_error_report(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = ErrorAnalysisReport(
                    owner_id=data["owner_id"],
                    project_id=_uuid(data["project_id"]),
                    evaluation_id=_uuid(data["evaluation_id"]),
                    run_id=_uuid(data["run_id"]),
                    source_prediction_artifact_id=_uuid(data["source_prediction_artifact_id"]),
                    group_by_field=data["group_by_field"],
                    summary_json=dict(data["summary_json"]),
                    examples=list(data["examples"]),
                    researcher_annotations=dict(data["researcher_annotations"]),
                )
                session.add(row)
                session.flush()
                return _error_payload(row)

    def get_error_report(self, owner_id: str, report_id: str) -> dict[str, Any] | None:
        rid = _maybe_uuid(report_id)
        if rid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ErrorAnalysisReport).where(ErrorAnalysisReport.owner_id == owner_id, ErrorAnalysisReport.id == rid))
            return _error_payload(row) if row else None

    def list_error_reports_for_eval(self, owner_id: str, evaluation_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ErrorAnalysisReport)
                .where(ErrorAnalysisReport.owner_id == owner_id, ErrorAnalysisReport.evaluation_id == _uuid(evaluation_id))
                .order_by(desc(ErrorAnalysisReport.created_at))
            ).all()
            return [_error_payload(r) for r in rows]

    def create_robustness_evaluation(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = RobustnessEvaluation(
                    owner_id=data["owner_id"],
                    project_id=_uuid(data["project_id"]),
                    experiment_id=_uuid(data["experiment_id"]),
                    run_id=_uuid(data["run_id"]),
                    baseline_evaluation_id=_uuid(data["baseline_evaluation_id"]),
                    original_dataset_version_id=_uuid(data["original_dataset_version_id"]),
                    domain_id=data["domain_id"],
                    transformation_id=data["transformation_id"],
                    transformation_parameters=dict(data["transformation_parameters"]),
                    transformation_sha256=data["transformation_sha256"],
                    severity_level=float(data["severity_level"]),
                    random_seed=int(data["random_seed"]),
                    perturbed_predictions_artifact_id=_uuid(data["perturbed_predictions_artifact_id"]),
                    baseline_metrics=dict(data["baseline_metrics"]),
                    perturbed_metrics=dict(data["perturbed_metrics"]),
                    degradation_deltas=dict(data["degradation_deltas"]),
                    original_dataset_mutated=bool(data.get("original_dataset_mutated", False)),
                    notes=data.get("notes") or "",
                )
                session.add(row)
                session.flush()
                return _robustness_payload(row)

    def list_robustness_for_evaluation(self, owner_id: str, evaluation_id: str) -> list[dict[str, Any]]:
        eid = _maybe_uuid(evaluation_id)
        if eid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(RobustnessEvaluation)
                .where(RobustnessEvaluation.owner_id == owner_id, RobustnessEvaluation.baseline_evaluation_id == eid)
                .order_by(desc(RobustnessEvaluation.created_at))
            ).all()
            return [_robustness_payload(r) for r in rows]

    # ---- HPO Studies, Trials & Proposals ----
    def create_optimization_study(self, *, study_data: dict[str, Any], planned_trials: list[dict[str, Any]]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                study = OptimizationStudy(
                    owner_id=study_data["owner_id"],
                    project_id=_uuid(study_data["project_id"]),
                    experiment_id=_uuid(study_data["experiment_id"]),
                    base_config_version_id=_uuid(study_data["base_config_version_id"]),
                    name=study_data["name"],
                    strategy=study_data["strategy"],
                    objective_metric=study_data["objective_metric"],
                    direction=study_data["direction"],
                    evaluation_split=study_data["evaluation_split"],
                    search_space=list(study_data["search_space"]),
                    trial_budget=int(study_data["trial_budget"]),
                    max_concurrent_trials=int(study_data["max_concurrent_trials"]),
                    time_budget_seconds=int(study_data["time_budget_seconds"]),
                    compute_budget_cpu_seconds=int(study_data["compute_budget_cpu_seconds"]),
                    early_stopping_patience=int(study_data["early_stopping_patience"]),
                    seed=int(study_data["seed"]),
                    status=study_data["status"],
                )
                session.add(study)
                session.flush()
                trows: list[OptimizationTrial] = []
                for t in planned_trials:
                    tr = OptimizationTrial(
                        study_id=study.id,
                        owner_id=study.owner_id,
                        trial_number=int(t["trial_number"]),
                        params=dict(t["params"]),
                        rung_epoch_limit=int(t["rung_epoch_limit"]),
                        bracket=int(t["bracket"]),
                        status=t["status"],
                    )
                    session.add(tr)
                    trows.append(tr)
                session.flush()
                return _opt_study_payload(study, trows)

    def get_optimization_study(self, owner_id: str, study_id: str) -> dict[str, Any] | None:
        sid = _maybe_uuid(study_id)
        if sid is None:
            return None
        with self._session_factory() as session:
            study = session.scalar(select(OptimizationStudy).where(OptimizationStudy.owner_id == owner_id, OptimizationStudy.id == sid))
            if study is None:
                return None
            trials = session.scalars(select(OptimizationTrial).where(OptimizationTrial.study_id == study.id).order_by(asc(OptimizationTrial.trial_number))).all()
            return _opt_study_payload(study, list(trials))

    def update_optimization_study_status(self, study_id: str, status: str) -> None:
        with self._session_factory() as session:
            with session.begin():
                row = session.get(OptimizationStudy, _uuid(study_id))
                if row:
                    row.status = status
                    row.updated_at = datetime.now(timezone.utc)

    def update_optimization_trial(self, trial_id: str, *, updates: dict[str, Any]) -> None:
        with self._session_factory() as session:
            with session.begin():
                row = session.get(OptimizationTrial, _uuid(trial_id))
                if row is None:
                    return
                for field in ("status", "objective_value"):
                    if field in updates:
                        setattr(row, field, updates[field])
                for uuid_field in ("config_version_id", "run_id", "execution_job_id"):
                    if uuid_field in updates:
                        setattr(row, uuid_field, _maybe_uuid(updates[uuid_field]))
                row.updated_at = datetime.now(timezone.utc)

    def create_optimization_proposal(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = ModelOptimizationProposal(
                    owner_id=data["owner_id"],
                    project_id=_uuid(data["project_id"]),
                    evaluation_id=_uuid(data["evaluation_id"]),
                    experiment_id=_uuid(data["experiment_id"]),
                    run_id=_uuid(data["run_id"]),
                    architecture_version_id=_uuid(data["architecture_version_id"]),
                    category=data["category"],
                    title=data["title"],
                    origin=data["origin"],
                    proposed_change=dict(data["proposed_change"]),
                    observed_evidence=dict(data["observed_evidence"]),
                    expected_effect_hypothesis=data["expected_effect_hypothesis"],
                    reasoning=data["reasoning"],
                    estimated_resource_implications=dict(data["estimated_resource_implications"]),
                    validation_plan=data["validation_plan"],
                    risks=list(data["risks"]),
                    approval_status=data["approval_status"],
                )
                session.add(row)
                session.flush()
                return _proposal_payload(row)

    def list_proposals_for_evaluation(self, owner_id: str, evaluation_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ModelOptimizationProposal)
                .where(ModelOptimizationProposal.owner_id == owner_id, ModelOptimizationProposal.evaluation_id == _uuid(evaluation_id))
                .order_by(desc(ModelOptimizationProposal.created_at))
            ).all()
            return [_proposal_payload(r) for r in rows]

    def get_optimization_proposal(self, owner_id: str, proposal_id: str) -> dict[str, Any] | None:
        pid = _maybe_uuid(proposal_id)
        if pid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ModelOptimizationProposal).where(ModelOptimizationProposal.owner_id == owner_id, ModelOptimizationProposal.id == pid))
            return _proposal_payload(row) if row else None

    def update_optimization_proposal(
        self,
        owner_id: str,
        proposal_id: str,
        *,
        approval_status: str,
        review_notes: str = "",
        resulting_config_version_id: str | None = None,
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ModelOptimizationProposal).where(ModelOptimizationProposal.owner_id == owner_id, ModelOptimizationProposal.id == _uuid(proposal_id))
                )
                if row is None:
                    raise ValueError(f"Proposal '{proposal_id}' not found.")
                row.approval_status = approval_status
                row.review_notes = review_notes
                if resulting_config_version_id:
                    row.resulting_config_version_id = _uuid(resulting_config_version_id)
                row.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _proposal_payload(row)

    # ---- Reports ----
    def upsert_evaluation_report(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                eid = _uuid(data["evaluation_id"])
                row = session.scalar(select(EvaluationReport).where(EvaluationReport.evaluation_id == eid))
                if row is None:
                    row = EvaluationReport(
                        owner_id=data["owner_id"],
                        project_id=_uuid(data["project_id"]),
                        evaluation_id=eid,
                        experiment_id=_uuid(data["experiment_id"]),
                        run_id=_uuid(data["run_id"]),
                        report_json=dict(data["report_json"]),
                        warnings=list(data["warnings"]),
                        limitations=list(data["limitations"]),
                    )
                    session.add(row)
                    session.flush()
                else:
                    row.report_json = dict(data["report_json"])
                    row.warnings = list(data["warnings"])
                    row.limitations = list(data["limitations"])
                    row.updated_at = datetime.now(timezone.utc)
                    session.flush()
                return {
                    "id": str(row.id),
                    "owner_id": row.owner_id,
                    "project_id": str(row.project_id),
                    "evaluation_id": str(row.evaluation_id),
                    "experiment_id": str(row.experiment_id),
                    "run_id": str(row.run_id),
                    "report_json": dict(row.report_json),
                    "warnings": list(row.warnings),
                    "limitations": list(row.limitations),
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                }

    def get_artifact(self, owner_id: str, artifact_id: str) -> dict[str, Any] | None:
        aid = _maybe_uuid(artifact_id)
        if aid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ExecutionArtifact).where(ExecutionArtifact.owner_id == owner_id, ExecutionArtifact.id == aid)
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "job_id": str(row.job_id),
                "relative_path": row.relative_path,
                "artifact_type": row.artifact_type,
                "size_bytes": int(row.size_bytes),
                "sha256": row.sha256,
                "media_type": row.media_type,
                "storage_uri": row.storage_uri,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
