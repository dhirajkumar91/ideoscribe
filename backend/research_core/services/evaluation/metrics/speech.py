"""Speech recognition metrics (WER, CER, Substitutions, Deletions, Insertions via edit-distance alignment)."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import ResearchInputValidationError
from research_core.services.evaluation.metrics.base import ComputedMetricResult, MetricCalculator
from research_core.services.evaluation.schemas import PredictionRecord


def align_sequence(ref: list[str], hyp: list[str]) -> tuple[int, int, int]:
    """Return (substitutions, deletions, insertions) using minimum Levenshtein edit distance."""
    n, m = len(ref), len(hyp)
    # dp[i][j] = (total_edits, sub, del, ins)
    dp: list[list[tuple[int, int, int, int]]] = [[(0, 0, 0, 0)] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dp[i][0] = (i, 0, i, 0)
    for j in range(1, m + 1):
        dp[0][j] = (j, 0, 0, j)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            if ref[i - 1] == hyp[j - 1]:
                dp[i][j] = dp[i - 1][j - 1]
            else:
                sub = (dp[i - 1][j - 1][0] + 1, dp[i - 1][j - 1][1] + 1, dp[i - 1][j - 1][2], dp[i - 1][j - 1][3])
                dele = (dp[i - 1][j][0] + 1, dp[i - 1][j][1], dp[i - 1][j][2] + 1, dp[i - 1][j][3])
                ins = (dp[i][j - 1][0] + 1, dp[i][j - 1][1], dp[i][j - 1][2], dp[i][j - 1][3] + 1)
                dp[i][j] = min(sub, dele, ins, key=lambda x: x[0])
    _, s, d, ins_cnt = dp[n][m]
    return s, d, ins_cnt


def _require_text_pairs(records: list[PredictionRecord]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for r in records:
        if not isinstance(r.prediction, str) or not isinstance(r.ground_truth, str):
            raise ResearchInputValidationError(
                f"Speech metric requires string hypothesis & reference on sample '{r.sample_id}'."
            )
        out.append((r.ground_truth.strip(), r.prediction.strip()))
    return out


class SpeechMetric(MetricCalculator):
    def __init__(self, metric_name: str) -> None:
        self._name = metric_name

    @property
    def name(self) -> str:
        return self._name

    @property
    def definition_version(self) -> str:
        return f"speech.{self._name}.v1"

    @property
    def higher_is_better(self) -> bool:
        return False

    def compute(self, records: list[PredictionRecord], *, config: dict[str, Any] | None = None) -> ComputedMetricResult:
        pairs = _require_text_pairs(records)
        total_ref_tokens = 0
        total_sub = 0
        total_del = 0
        total_ins = 0
        per_sample_rates: list[float] = []

        use_chars = self._name == "cer"
        for ref_txt, hyp_txt in pairs:
            ref_seq = list(ref_txt) if use_chars else ref_txt.split()
            hyp_seq = list(hyp_txt) if use_chars else hyp_txt.split()
            s, d, i = align_sequence(ref_seq, hyp_seq)
            total_sub += s
            total_del += d
            total_ins += i
            denom = len(ref_seq)
            total_ref_tokens += denom
            per_sample_rates.append((s + d + i) / max(1, denom))

        if self._name in {"wer", "cer"} and total_ref_tokens == 0:
            raise ResearchInputValidationError(f"Cannot compute {self._name.upper()} when total reference length is 0.")

        value_map = {
            "wer": (total_sub + total_del + total_ins) / max(1, total_ref_tokens),
            "cer": (total_sub + total_del + total_ins) / max(1, total_ref_tokens),
            "substitution_count": float(total_sub),
            "deletion_count": float(total_del),
            "insertion_count": float(total_ins),
        }
        return ComputedMetricResult(
            name=self._name,
            value=value_map[self._name],
            unit="rate" if self._name in {"wer", "cer"} else "count",
            definition_version=self.definition_version,
            higher_is_better=False,
            sample_count=len(records),
            details={"substitutions": total_sub, "deletions": total_del, "insertions": total_ins, "reference_units": total_ref_tokens},
            per_sample_scores=per_sample_rates if self._name in {"wer", "cer"} else None,
        )
