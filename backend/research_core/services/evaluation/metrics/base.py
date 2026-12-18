"""Base metric calculator contracts for pluggable Phase 8 evaluation."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from research_core.services.evaluation.schemas import PredictionRecord


@dataclass(frozen=True)
class ComputedMetricResult:
    name: str
    value: float
    unit: str = ""
    definition_version: str = "1.0.0"
    aggregation_method: str = "dataset"
    higher_is_better: bool = True
    sample_count: int = 0
    details: dict[str, Any] = field(default_factory=dict)
    per_sample_scores: list[float] | None = None


class MetricCalculator(ABC):
    @property
    @abstractmethod
    def name(self) -> str: ...

    @property
    @abstractmethod
    def definition_version(self) -> str: ...

    @property
    @abstractmethod
    def higher_is_better(self) -> bool: ...

    @abstractmethod
    def compute(
        self,
        records: list[PredictionRecord],
        *,
        config: dict[str, Any] | None = None,
    ) -> ComputedMetricResult: ...
