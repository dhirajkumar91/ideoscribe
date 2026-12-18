"""10-point Phase 8 pre-evaluation validation enforcing run provenance, immutability, and holdout protection."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.services.evaluation.metrics.registry import MetricRegistry, create_default_metric_registry
from research_core.services.evaluation.schemas import EvaluationCreateInput

_TASK_METRIC_HINTS: dict[str, set[str]] = {
    "classification": {
        "accuracy", "precision", "recall", "f1_score", "macro_f1", "micro_f1",
        "weighted_f1", "roc_auc", "pr_auc", "specificity", "sensitivity",
        "balanced_accuracy", "confusion_matrix",
    },
    "tabular": {
        "accuracy", "precision", "recall", "f1_score", "macro_f1", "micro_f1",
        "weighted_f1", "roc_auc", "pr_auc", "balanced_accuracy", "confusion_matrix",
        "mae", "mse", "rmse", "r_squared", "explained_variance", "mape",
    },
    "regression": {"mae", "mse", "rmse", "r_squared", "explained_variance", "mape"},
    "speech_recognition": {"wer", "cer", "substitution_count", "deletion_count", "insertion_count", "accuracy", "macro_f1"},
    "nlp": {"bleu", "rouge", "exact_match", "token_precision", "token_recall", "perplexity", "accuracy", "macro_f1"},
    "vision": {"iou", "mean_iou", "dice", "accuracy", "macro_f1", "roc_auc", "pr_auc"},
    "custom": set(),
}


def validate_evaluation_prerequisites(
    *,
    repo: Any,
    owner_id: str,
    run_id: str,
    payload: EvaluationCreateInput,
    metric_registry: MetricRegistry | None = None,
) -> dict[str, Any]:
    """Validate run ownership, completed status, immutable provenance, split alignment, and prediction artifact."""
    registry = metric_registry or create_default_metric_registry()
    run = repo.get_run(owner_id, run_id)
    if run is None:
        raise AnalysisNotFoundError(f"Experiment run '{run_id}' not found.")

    exp = repo.get_experiment(owner_id, run["experiment_id"])
    if exp is None or exp["project_id"] != run["project_id"]:
        raise ResearchInputValidationError("Run does not belong to an accessible experiment in this project.")

    job = repo.get_execution_job(owner_id, run["execution_job_id"])
    if job is None:
        raise AnalysisNotFoundError("Execution job linked to run was not found.")
    if job.get("status") != "succeeded":
        raise ResearchInputValidationError(
            f"Cannot evaluate run '{run_id}' because execution job status is '{job.get('status')}' (must be 'succeeded')."
        )

    cfg_ver = repo.get_config_version(owner_id, exp["id"], run["config_version_id"])
    if cfg_ver is None:
        raise ResearchInputValidationError("Run configuration version snapshot missing.")

    dver = repo.get_dataset_version(owner_id, run["dataset_version_id"])
    if dver is None or dver["project_id"] != run["project_id"] or not dver.get("is_locked"):
        raise ResearchInputValidationError("Dataset version mismatch or dataset is not immutable.")

    target_split_id = payload.dataset_split_id or run["dataset_split_id"]
    if target_split_id != run["dataset_split_id"]:
        raise ResearchInputValidationError("Evaluation split_id does not match the run's approved dataset split.")

    split = repo.get_dataset_split(owner_id, target_split_id)
    if split is None or split["status"] != "approved" or not split.get("leakage_check_passed", True):
        raise ResearchInputValidationError("Referenced dataset split must exist, be approved, and pass leakage checks.")

    split_name_norm = payload.split_name.strip().lower()
    if split_name_norm == "test" and not payload.allow_final_test_evaluation:
        raise ResearchInputValidationError("Held-out test evaluation requires explicit allow_final_test_evaluation=True.")

    metrics = payload.selected_metrics or _default_metrics_for_task(payload.task_type)
    allowed_for_task = _TASK_METRIC_HINTS.get(payload.task_type, set())
    for m in metrics:
        m_low = m.strip().lower()
        if not registry.has(m_low) and payload.task_type != "custom":
            raise ResearchInputValidationError(f"Metric '{m}' is not supported by the built-in registry.")
        if allowed_for_task and m_low not in allowed_for_task:
            raise ResearchInputValidationError(
                f"Metric '{m}' is incompatible with task_type '{payload.task_type}'."
            )

    artifacts = repo.list_artifacts_for_job(owner_id, job["id"])
    pred_art = None
    if payload.prediction_artifact_id:
        pred_art = next((a for a in artifacts if a["id"] == payload.prediction_artifact_id), None)
        if pred_art is None:
            raise ResearchInputValidationError("Specified prediction_artifact_id does not belong to this run's execution job.")
    else:
        pred_art = next(
            (
                a
                for a in artifacts
                if a.get("artifact_type") == "predictions"
                or "predict" in str(a.get("relative_path") or "").lower()
            ),
            None,
        )
    if pred_art is None:
        raise ResearchInputValidationError(
            "No prediction artifact found on this run. Produce a valid JSON/JSONL prediction artifact via sandboxed execution before evaluating."
        )

    repro = repo.get_reproducibility_manifest(owner_id, run["id"])
    return {
        "experiment": exp,
        "run": run,
        "job": job,
        "config_version": cfg_ver,
        "dataset_version": dver,
        "dataset_split": split,
        "prediction_artifact": pred_art,
        "selected_metrics": [m.strip().lower() for m in metrics],
        "reproducibility_fingerprint": (repro or {}).get("fingerprint_sha256"),
    }


def _default_metrics_for_task(task_type: str) -> list[str]:
    return {
        "classification": ["accuracy", "macro_f1", "precision", "recall"],
        "tabular": ["accuracy", "macro_f1"],
        "regression": ["mae", "rmse", "r_squared"],
        "speech_recognition": ["wer", "cer", "substitution_count", "deletion_count", "insertion_count"],
        "nlp": ["exact_match", "rouge", "bleu"],
        "vision": ["iou", "dice"],
        "custom": ["primary_metric"],
    }.get(task_type, ["accuracy"])
