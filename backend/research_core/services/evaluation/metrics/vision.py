"""Computer vision segmentation/detection metrics (IoU, Mean IoU, Dice) + runtime performance metrics."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import ResearchInputValidationError
from research_core.services.evaluation.metrics.base import ComputedMetricResult, MetricCalculator
from research_core.services.evaluation.schemas import PredictionRecord


def _box_iou(a: list[float], b: list[float]) -> float:
    ax1, ay1, ax2, ay2 = [float(v) for v in a]
    bx1, by1, bx2, by2 = [float(v) for v in b]
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0.0 else 0.0


class VisionMetric(MetricCalculator):
    def __init__(self, metric_name: str) -> None:
        self._name = metric_name

    @property
    def name(self) -> str:
        return self._name

    @property
    def definition_version(self) -> str:
        return f"vision.{self._name}.v1"

    @property
    def higher_is_better(self) -> bool:
        return True

    def compute(self, records: list[PredictionRecord], *, config: dict[str, Any] | None = None) -> ComputedMetricResult:
        per_sample: list[float] = []
        for r in records:
            if isinstance(r.prediction, list) and isinstance(r.ground_truth, list) and len(r.prediction) == 4 and len(r.ground_truth) == 4 and all(isinstance(x, (int, float)) for x in r.prediction):
                iou = _box_iou(r.prediction, r.ground_truth)
                score = (2 * iou / (1 + iou)) if self._name == "dice" else iou
                per_sample.append(score)
            elif isinstance(r.prediction, list) and isinstance(r.ground_truth, list):
                p_set = set(range(len(r.prediction))) if False else [idx for idx, v in enumerate(r.prediction) if bool(v)]
                g_set = [idx for idx, v in enumerate(r.ground_truth) if bool(v)]
                ps, gs = set(p_set), set(g_set)
                inter = len(ps & gs)
                if self._name == "dice":
                    denom = len(ps) + len(gs)
                    per_sample.append((2 * inter / denom) if denom else 1.0)
                else:
                    union = len(ps | gs)
                    per_sample.append((inter / union) if union else 1.0)
            else:
                raise ResearchInputValidationError(
                    f"Vision IoU/Dice metric requires 4-coord bounding box or binary mask list on '{r.sample_id}'."
                )
        return ComputedMetricResult(
            name=self._name,
            value=sum(per_sample) / len(per_sample),
            unit="ratio",
            definition_version=self.definition_version,
            higher_is_better=True,
            sample_count=len(records),
            per_sample_scores=per_sample,
        )
