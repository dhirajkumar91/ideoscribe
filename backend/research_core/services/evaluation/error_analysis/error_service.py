"""Sample-level and pseudonymous group error analysis engine (zero fabricated examples)."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from adapters.storage.local_stores import LocalExperimentArtifactStore
from research_core.config import PlatformSettings
from research_core.exceptions import AnalysisNotFoundError
from research_core.services.evaluation.metrics.speech import align_sequence
from research_core.services.evaluation.prediction_contract import (
    iter_prediction_chunks,
    load_and_verify_prediction_bytes,
)
from research_core.services.evaluation.schemas import ErrorAnalysisInput
from research_core.storage.base import ExperimentArtifactStore


def _anonymize_group(raw_group: Any) -> str:
    txt = str(raw_group or "").strip()
    if not txt:
        return "unspecified"
    # Preserve pseudonymous IDs without expanding email/PII-looking tokens
    if "@" in txt:
        import hashlib

        return f"grp_{hashlib.sha256(txt.encode('utf-8')).hexdigest()[:10]}"
    return txt[:80]


class ErrorAnalysisService:
    def __init__(self, repository: Any, *, artifact_store: ExperimentArtifactStore | None = None) -> None:
        self._repo = repository
        self._artifact_store = artifact_store

    def _store(self) -> ExperimentArtifactStore:
        if self._artifact_store is not None:
            return self._artifact_store
        return LocalExperimentArtifactStore(PlatformSettings.from_env().storage.experiment_artifacts_dir)

    def analyze(
        self,
        *,
        owner_id: str,
        evaluation_id: str,
        payload: ErrorAnalysisInput,
    ) -> dict[str, Any]:
        ev = self._repo.get_evaluation(owner_id, evaluation_id)
        if ev is None:
            raise AnalysisNotFoundError(f"Evaluation '{evaluation_id}' not found.")
        pred_art = self._repo.get_artifact(owner_id, ev["source_prediction_artifact_id"]) if ev.get("source_prediction_artifact_id") else None
        if pred_art is None:
            raise AnalysisNotFoundError("Prediction artifact required for error analysis was not found.")

        raw = load_and_verify_prediction_bytes(
            artifact=pred_art,
            owner_id=owner_id,
            project_id=ev["project_id"],
            artifact_store=self._store(),
        )

        records = []
        for chunk in iter_prediction_chunks(raw, expected_split_name=ev["split_name"]):
            records.extend(chunk)

        task = ev["task_type"]
        total_samples = len(records)
        error_examples: list[dict[str, Any]] = []
        class_errors: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "errors": 0, "false_positives": 0, "false_negatives": 0})
        confidence_buckets: dict[str, dict[str, int]] = {
            "low (<0.5)": {"total": 0, "errors": 0},
            "medium (0.5-0.8)": {"total": 0, "errors": 0},
            "high (>=0.8)": {"total": 0, "errors": 0},
            "unreported": {"total": 0, "errors": 0},
        }
        group_stats: dict[str, dict[str, Any]] = defaultdict(lambda: {"total": 0, "errors": 0, "total_metric_sum": 0.0})
        speech_totals = {"substitutions": 0, "deletions": 0, "insertions": 0, "reference_words": 0}
        reg_residuals: list[float] = []

        group_field = payload.group_by_field
        missing_group_count = 0

        for rec in records:
            grp_raw = (
                rec.metadata.get(group_field)
                if group_field
                else (rec.speaker_id or rec.group_id or (rec.metadata or {}).get("severity_group") or (rec.metadata or {}).get("recording_condition"))
            )
            if grp_raw is None:
                missing_group_count += 1
            grp_key = _anonymize_group(grp_raw)

            conf = rec.confidence
            if conf is None:
                bkt = "unreported"
            elif conf < 0.5:
                bkt = "low (<0.5)"
            elif conf < 0.8:
                bkt = "medium (0.5-0.8)"
            else:
                bkt = "high (>=0.8)"
            confidence_buckets[bkt]["total"] += 1

            is_err = False
            err_detail: dict[str, Any] = {}

            if task == "speech_recognition":
                ref_w = str(rec.ground_truth).strip().split()
                hyp_w = str(rec.prediction).strip().split()
                sub, dele, ins = align_sequence(ref_w, hyp_w)
                speech_totals["substitutions"] += sub
                speech_totals["deletions"] += dele
                speech_totals["insertions"] += ins
                speech_totals["reference_words"] += len(ref_w)
                wer = (sub + dele + ins) / max(1, len(ref_w))
                group_stats[grp_key]["total_metric_sum"] += wer
                is_err = (sub + dele + ins) > 0
                if is_err:
                    err_detail = {"substitutions": sub, "deletions": dele, "insertions": ins, "sample_wer": wer}
            elif task == "regression":
                diff = float(rec.prediction) - float(rec.ground_truth)
                abs_err = abs(diff)
                reg_residuals.append(diff)
                group_stats[grp_key]["total_metric_sum"] += abs_err
                is_err = abs_err > 0.0
                err_detail = {"residual": diff, "abs_error": abs_err}
            else:
                gt_key = str(rec.ground_truth)
                pred_key = str(rec.prediction)
                class_errors[gt_key]["total"] += 1
                is_err = rec.prediction != rec.ground_truth
                if is_err:
                    class_errors[gt_key]["errors"] += 1
                    class_errors[gt_key]["false_negatives"] += 1
                    class_errors[pred_key]["false_positives"] += 1
                    err_detail = {"error_type": "misclassification"}

            group_stats[grp_key]["total"] += 1
            if is_err:
                confidence_buckets[bkt]["errors"] += 1
                group_stats[grp_key]["errors"] += 1
                if len(error_examples) < payload.max_examples:
                    error_examples.append({
                        "sample_id": rec.sample_id,
                        "group": grp_key,
                        "ground_truth": rec.ground_truth,
                        "prediction": rec.prediction,
                        "confidence": rec.confidence,
                        **err_detail,
                    })

        group_breakdown = {
            grp: {
                "total_samples": st["total"],
                "error_count": st["errors"],
                "error_rate": st["errors"] / max(1, st["total"]),
                **(
                    {"mean_sample_wer": st["total_metric_sum"] / max(1, st["total"])}
                    if task == "speech_recognition"
                    else ({"mae": st["total_metric_sum"] / max(1, st["total"])} if task == "regression" else {})
                ),
            }
            for grp, st in sorted(group_stats.items())
        }

        summary = {
            "total_samples": total_samples,
            "error_count": sum(st["errors"] for st in group_stats.values()),
            "missing_group_metadata_count": missing_group_count,
            "class_error_distribution": dict(class_errors),
            "confidence_buckets": confidence_buckets,
            "group_breakdown": group_breakdown,
            **({"speech_error_breakdown": speech_totals} if task == "speech_recognition" else {}),
            **(
                {
                    "regression_residuals": {
                        "mean_residual": sum(reg_residuals) / max(1, len(reg_residuals)),
                        "max_abs_error": max((abs(r) for r in reg_residuals), default=0.0),
                    }
                }
                if task == "regression"
                else {}
            ),
        }

        return self._repo.create_error_report({
            "owner_id": owner_id,
            "project_id": ev["project_id"],
            "evaluation_id": ev["id"],
            "run_id": ev["run_id"],
            "source_prediction_artifact_id": pred_art["id"],
            "group_by_field": group_field or "auto_pseudonymous_group",
            "summary_json": summary,
            "examples": error_examples,
            "researcher_annotations": dict(payload.researcher_annotations or {}),
        })

    def get_report(self, owner_id: str, report_id: str) -> dict[str, Any]:
        row = self._repo.get_error_report(owner_id, report_id)
        if row is None:
            raise AnalysisNotFoundError(f"Error analysis report '{report_id}' not found.")
        return row
