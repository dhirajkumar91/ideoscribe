"""Pluggable metric computation registry supporting built-in and registered custom metrics."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import ResearchInputValidationError
from research_core.services.evaluation.metrics.base import ComputedMetricResult, MetricCalculator
from research_core.services.evaluation.metrics.classification import (
    AccuracyMetric,
    BalancedAccuracyMetric,
    BinaryOrMacroPRFMetric,
    ConfusionMatrixMetric,
    PrAucMetric,
    RocAucMetric,
    SensitivitySpecificityMetric,
)
from research_core.services.evaluation.metrics.nlp import NLPMetric
from research_core.services.evaluation.metrics.regression import RegressionMetric
from research_core.services.evaluation.metrics.speech import SpeechMetric
from research_core.services.evaluation.metrics.vision import VisionMetric
from research_core.services.evaluation.schemas import PredictionRecord


class MetricRegistry:
    def __init__(self) -> None:
        self._calculators: dict[str, MetricCalculator] = {}

    def register(self, calculator: MetricCalculator) -> None:
        key = calculator.name.strip().lower()
        self._calculators[key] = calculator

    def get(self, name: str) -> MetricCalculator:
        key = str(name or "").strip().lower()
        calc = self._calculators.get(key)
        if calc is None:
            raise ResearchInputValidationError(f"Metric '{name}' is not registered in the evaluation metric registry.")
        return calc

    def has(self, name: str) -> bool:
        return str(name or "").strip().lower() in self._calculators

    def list_names(self) -> list[str]:
        return sorted(self._calculators.keys())

    def compute_selected(
        self,
        metric_names: list[str],
        records: list[PredictionRecord],
        *,
        config: dict[str, Any] | None = None,
    ) -> list[ComputedMetricResult]:
        if not records:
            raise ResearchInputValidationError("Cannot compute evaluation metrics on empty prediction records.")
        results: list[ComputedMetricResult] = []
        for raw_name in metric_names:
            calc = self.get(raw_name)
            results.append(calc.compute(records, config=config))
        return results


def create_default_metric_registry() -> MetricRegistry:
    reg = MetricRegistry()
    # Classification
    reg.register(AccuracyMetric())
    for cls_name, mode in [
        ("precision", "macro"),
        ("recall", "macro"),
        ("f1_score", "macro"),
        ("macro_f1", "macro"),
        ("micro_f1", "micro"),
        ("weighted_f1", "weighted"),
    ]:
        reg.register(BinaryOrMacroPRFMetric(cls_name, mode=mode))
    reg.register(BalancedAccuracyMetric())
    reg.register(SensitivitySpecificityMetric("sensitivity"))
    reg.register(SensitivitySpecificityMetric("specificity"))
    reg.register(ConfusionMatrixMetric())
    reg.register(RocAucMetric())
    reg.register(PrAucMetric())

    # Regression
    for rname, higher, unit in [
        ("mae", False, "abs_error"),
        ("mse", False, "sq_error"),
        ("rmse", False, "rmse"),
        ("r_squared", True, "ratio"),
        ("explained_variance", True, "ratio"),
        ("mape", False, "percent"),
    ]:
        reg.register(RegressionMetric(rname, higher_is_better=higher, unit=unit))

    # Speech
    for sname in ("wer", "cer", "substitution_count", "deletion_count", "insertion_count"):
        reg.register(SpeechMetric(sname))

    # NLP
    for nname, higher in [
        ("bleu", True),
        ("rouge", True),
        ("exact_match", True),
        ("token_precision", True),
        ("token_recall", True),
        ("perplexity", False),
    ]:
        reg.register(NLPMetric(nname, higher_is_better=higher))

    # Vision
    for vname in ("iou", "mean_iou", "dice"):
        reg.register(VisionMetric(vname))

    return reg
