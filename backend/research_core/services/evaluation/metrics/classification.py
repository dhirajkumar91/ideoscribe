"""Pluggable classification metrics including confusion matrix, macro/micro/weighted F1, ROC-AUC & PR-AUC."""

from __future__ import annotations

from collections import Counter
from typing import Any

from research_core.exceptions import ResearchInputValidationError
from research_core.services.evaluation.metrics.base import ComputedMetricResult, MetricCalculator
from research_core.services.evaluation.schemas import PredictionRecord


def _extract_positive_prob(rec: PredictionRecord, positive_label: Any) -> float:
    scores = rec.probability_scores
    if scores is None:
        raise ResearchInputValidationError(
            f"Sample '{rec.sample_id}' lacks probability_scores required for curve AUC computation."
        )
    if isinstance(scores, dict):
        if str(positive_label) in scores:
            return float(scores[str(positive_label)])
        if positive_label in scores:
            return float(scores[positive_label])
        raise ResearchInputValidationError(
            f"probability_scores dict on '{rec.sample_id}' missing positive class '{positive_label}'."
        )
    if isinstance(scores, list):
        if len(scores) == 2:
            return float(scores[1])
        if len(scores) == 1:
            return float(scores[0])
    raise ResearchInputValidationError(f"Unsupported probability_scores format on '{rec.sample_id}'.")


def _prf_by_class(records: list[PredictionRecord]) -> tuple[list[Any], dict[Any, tuple[float, float, float, int]]]:
    labels = sorted({rec.ground_truth for rec in records} | {rec.prediction for rec in records}, key=str)
    stats: dict[Any, tuple[float, float, float, int]] = {}
    for lbl in labels:
        tp = sum(1 for r in records if r.prediction == lbl and r.ground_truth == lbl)
        fp = sum(1 for r in records if r.prediction == lbl and r.ground_truth != lbl)
        fn = sum(1 for r in records if r.prediction != lbl and r.ground_truth == lbl)
        support = sum(1 for r in records if r.ground_truth == lbl)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        stats[lbl] = (prec, rec, f1, support)
    return labels, stats


class AccuracyMetric(MetricCalculator):
    name = "accuracy"
    definition_version = "cls.accuracy.v1"
    higher_is_better = True

    def compute(self, records: list[PredictionRecord], *, config: dict[str, Any] | None = None) -> ComputedMetricResult:
        per_sample = [1.0 if r.prediction == r.ground_truth else 0.0 for r in records]
        val = sum(per_sample) / len(per_sample)
        return ComputedMetricResult(
            name=self.name,
            value=val,
            unit="ratio",
            definition_version=self.definition_version,
            higher_is_better=True,
            sample_count=len(records),
            per_sample_scores=per_sample,
        )


class BinaryOrMacroPRFMetric(MetricCalculator):
    def __init__(self, metric_name: str, *, mode: str = "macro") -> None:
        self._name = metric_name
        self._mode = mode

    @property
    def name(self) -> str:
        return self._name

    @property
    def definition_version(self) -> str:
        return f"cls.{self._name}.v1"

    @property
    def higher_is_better(self) -> bool:
        return True

    def compute(self, records: list[PredictionRecord], *, config: dict[str, Any] | None = None) -> ComputedMetricResult:
        labels, stats = _prf_by_class(records)
        pos_label = (config or {}).get("positive_label", 1)

        if self._name in {"precision", "recall", "f1_score"} and len(labels) <= 2 and pos_label in stats:
            prec, rec, f1, _ = stats[pos_label]
            val = {"precision": prec, "recall": rec, "f1_score": f1}[self._name]
        elif self._mode == "micro":
            tp = sum(1 for r in records if r.prediction == r.ground_truth)
            val = tp / len(records)
        elif self._mode == "weighted":
            total_sup = sum(s[3] for s in stats.values()) or 1
            val = sum(s[2] * s[3] for s in stats.values()) / total_sup
        else:
            idx = 0 if "precision" in self._name else (1 if "recall" in self._name else 2)
            val = sum(s[idx] for s in stats.values()) / max(1, len(stats))

        return ComputedMetricResult(
            name=self.name,
            value=float(val),
            unit="ratio",
            definition_version=self.definition_version,
            higher_is_better=True,
            sample_count=len(records),
            details={"classes": [str(l) for l in labels]},
        )


class BalancedAccuracyMetric(MetricCalculator):
    name = "balanced_accuracy"
    definition_version = "cls.balanced_accuracy.v1"
    higher_is_better = True

    def compute(self, records: list[PredictionRecord], *, config: dict[str, Any] | None = None) -> ComputedMetricResult:
        _, stats = _prf_by_class(records)
        val = sum(s[1] for s in stats.values()) / max(1, len(stats))
        return ComputedMetricResult(name=self.name, value=val, unit="ratio", definition_version=self.definition_version, sample_count=len(records))


class SensitivitySpecificityMetric(MetricCalculator):
    def __init__(self, metric_name: str) -> None:
        self._name = metric_name

    @property
    def name(self) -> str:
        return self._name

    @property
    def definition_version(self) -> str:
        return f"cls.{self._name}.v1"

    @property
    def higher_is_better(self) -> bool:
        return True

    def compute(self, records: list[PredictionRecord], *, config: dict[str, Any] | None = None) -> ComputedMetricResult:
        pos = (config or {}).get("positive_label", 1)
        tp = sum(1 for r in records if r.ground_truth == pos and r.prediction == pos)
        fn = sum(1 for r in records if r.ground_truth == pos and r.prediction != pos)
        tn = sum(1 for r in records if r.ground_truth != pos and r.prediction != pos)
        fp = sum(1 for r in records if r.ground_truth != pos and r.prediction == pos)
        if self._name == "sensitivity":
            val = tp / (tp + fn) if (tp + fn) else 0.0
        else:
            val = tn / (tn + fp) if (tn + fp) else 0.0
        return ComputedMetricResult(name=self.name, value=val, unit="ratio", definition_version=self.definition_version, sample_count=len(records))


class ConfusionMatrixMetric(MetricCalculator):
    name = "confusion_matrix"
    definition_version = "cls.confusion_matrix.v1"
    higher_is_better = True

    def compute(self, records: list[PredictionRecord], *, config: dict[str, Any] | None = None) -> ComputedMetricResult:
        labels = sorted({rec.ground_truth for rec in records} | {rec.prediction for rec in records}, key=str)
        counts = Counter((rec.ground_truth, rec.prediction) for rec in records)
        matrix = [[int(counts[(actual, pred)]) for pred in labels] for actual in labels]
        acc = sum(1 for r in records if r.ground_truth == r.prediction) / len(records)
        return ComputedMetricResult(
            name=self.name,
            value=acc,
            unit="matrix_with_accuracy",
            definition_version=self.definition_version,
            sample_count=len(records),
            details={"labels": [str(l) for l in labels], "matrix": matrix},
        )


class RocAucMetric(MetricCalculator):
    name = "roc_auc"
    definition_version = "cls.roc_auc.v1"
    higher_is_better = True

    def compute(self, records: list[PredictionRecord], *, config: dict[str, Any] | None = None) -> ComputedMetricResult:
        pos_label = (config or {}).get("positive_label", 1)
        pairs = [(_extract_positive_prob(r, pos_label), 1 if r.ground_truth == pos_label else 0) for r in records]
        positives = [s for s, y in pairs if y == 1]
        negatives = [s for s, y in pairs if y == 0]
        if not positives or not negatives:
            raise ResearchInputValidationError("ROC-AUC requires both positive and negative ground-truth classes.")
        concordant = 0.0
        for sp in positives:
            for sn in negatives:
                if sp > sn:
                    concordant += 1.0
                elif sp == sn:
                    concordant += 0.5
        auc = concordant / (len(positives) * len(negatives))
        return ComputedMetricResult(name=self.name, value=auc, unit="auc", definition_version=self.definition_version, sample_count=len(records))


class PrAucMetric(MetricCalculator):
    name = "pr_auc"
    definition_version = "cls.pr_auc.v1"
    higher_is_better = True

    def compute(self, records: list[PredictionRecord], *, config: dict[str, Any] | None = None) -> ComputedMetricResult:
        pos_label = (config or {}).get("positive_label", 1)
        pairs = sorted(
            [(_extract_positive_prob(r, pos_label), 1 if r.ground_truth == pos_label else 0) for r in records],
            key=lambda x: x[0],
            reverse=True,
        )
        total_pos = sum(y for _, y in pairs)
        if total_pos == 0:
            raise ResearchInputValidationError("PR-AUC requires at least one positive ground-truth sample.")
        tp = 0
        ap = 0.0
        for idx, (_, y) in enumerate(pairs, start=1):
            if y == 1:
                tp += 1
                ap += tp / idx
        return ComputedMetricResult(name=self.name, value=ap / total_pos, unit="auc", definition_version=self.definition_version, sample_count=len(records))
