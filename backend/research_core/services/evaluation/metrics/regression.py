"""Pluggable regression metrics (MAE, MSE, RMSE, R2, Explained Variance, safe MAPE)."""

from __future__ import annotations

import math
from typing import Any

from research_core.exceptions import ResearchInputValidationError
from research_core.services.evaluation.metrics.base import ComputedMetricResult, MetricCalculator
from research_core.services.evaluation.schemas import PredictionRecord


def _numeric_pairs(records: list[PredictionRecord]) -> list[tuple[float, float]]:
    pairs: list[tuple[float, float]] = []
    for rec in records:
        try:
            pred = float(rec.prediction)
            gt = float(rec.ground_truth)
        except (TypeError, ValueError) as exc:
            raise ResearchInputValidationError(
                f"Sample '{rec.sample_id}' requires numeric prediction/ground_truth for regression metrics."
            ) from exc
        if not (math.isfinite(pred) and math.isfinite(gt)):
            raise ResearchInputValidationError(f"Non-finite numeric value in sample '{rec.sample_id}'.")
        pairs.append((pred, gt))
    return pairs


class RegressionMetric(MetricCalculator):
    def __init__(self, metric_name: str, *, higher_is_better: bool = False, unit: str = "") -> None:
        self._name = metric_name
        self._higher = higher_is_better
        self._unit = unit

    @property
    def name(self) -> str:
        return self._name

    @property
    def definition_version(self) -> str:
        return f"reg.{self._name}.v1"

    @property
    def higher_is_better(self) -> bool:
        return self._higher

    def compute(self, records: list[PredictionRecord], *, config: dict[str, Any] | None = None) -> ComputedMetricResult:
        pairs = _numeric_pairs(records)
        n = len(pairs)
        errors = [pred - gt for pred, gt in pairs]
        abs_errors = [abs(e) for e in errors]
        sq_errors = [e * e for e in errors]
        mean_gt = sum(gt for _, gt in pairs) / n

        if self._name == "mae":
            return ComputedMetricResult(name="mae", value=sum(abs_errors) / n, unit=self._unit, definition_version=self.definition_version, higher_is_better=False, sample_count=n, per_sample_scores=abs_errors)
        if self._name == "mse":
            return ComputedMetricResult(name="mse", value=sum(sq_errors) / n, unit=self._unit, definition_version=self.definition_version, higher_is_better=False, sample_count=n, per_sample_scores=sq_errors)
        if self._name == "rmse":
            return ComputedMetricResult(name="rmse", value=math.sqrt(sum(sq_errors) / n), unit=self._unit, definition_version=self.definition_version, higher_is_better=False, sample_count=n, per_sample_scores=sq_errors)
        if self._name == "r_squared":
            ss_tot = sum((gt - mean_gt) ** 2 for _, gt in pairs)
            if ss_tot == 0.0:
                raise ResearchInputValidationError("R-squared is undefined when ground_truth variance is zero.")
            val = 1.0 - (sum(sq_errors) / ss_tot)
            return ComputedMetricResult(name="r_squared", value=val, unit="ratio", definition_version=self.definition_version, higher_is_better=True, sample_count=n)
        if self._name == "explained_variance":
            var_y = sum((gt - mean_gt) ** 2 for _, gt in pairs) / n
            if var_y == 0.0:
                raise ResearchInputValidationError("Explained variance is undefined when ground_truth variance is zero.")
            mean_e = sum(errors) / n
            var_e = sum((e - mean_e) ** 2 for e in errors) / n
            return ComputedMetricResult(name="explained_variance", value=1.0 - (var_e / var_y), unit="ratio", definition_version=self.definition_version, higher_is_better=True, sample_count=n)
        if self._name == "mape":
            non_zero = [(pred, gt) for pred, gt in pairs if abs(gt) > 1e-12]
            if not non_zero:
                raise ResearchInputValidationError("MAPE is undefined because all ground_truth targets are zero.")
            pct = [abs(pred - gt) / abs(gt) * 100.0 for pred, gt in non_zero]
            skipped = n - len(non_zero)
            return ComputedMetricResult(
                name="mape",
                value=sum(pct) / len(non_zero),
                unit="percent",
                definition_version=self.definition_version,
                higher_is_better=False,
                sample_count=len(non_zero),
                details={"zero_targets_excluded": skipped},
                per_sample_scores=pct if skipped == 0 else None,
            )
        raise ResearchInputValidationError(f"Unknown regression metric '{self._name}'.")
