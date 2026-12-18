"""NLP evaluation metrics: Exact Match, Token Precision/Recall, ROUGE-L F1, BLEU-1/4, Perplexity."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

from research_core.exceptions import ResearchInputValidationError
from research_core.services.evaluation.metrics.base import ComputedMetricResult, MetricCalculator
from research_core.services.evaluation.schemas import PredictionRecord


def _lcs_length(a: list[str], b: list[str]) -> int:
    if not a or not b:
        return 0
    dp = [0] * (len(b) + 1)
    for tok_a in a:
        prev = 0
        for j, tok_b in enumerate(b, start=1):
            cur = dp[j]
            if tok_a == tok_b:
                dp[j] = prev + 1
            else:
                dp[j] = max(dp[j], dp[j - 1])
            prev = cur
    return dp[-1]


class NLPMetric(MetricCalculator):
    def __init__(self, metric_name: str, *, higher_is_better: bool = True) -> None:
        self._name = metric_name
        self._higher = higher_is_better

    @property
    def name(self) -> str:
        return self._name

    @property
    def definition_version(self) -> str:
        return f"nlp.{self._name}.v1"

    @property
    def higher_is_better(self) -> bool:
        return self._higher

    def compute(self, records: list[PredictionRecord], *, config: dict[str, Any] | None = None) -> ComputedMetricResult:
        if self._name == "perplexity":
            nlls: list[float] = []
            for r in records:
                meta_nll = (r.metadata or {}).get("avg_neg_log_likelihood")
                if meta_nll is not None:
                    nlls.append(float(meta_nll))
                elif isinstance(r.probability_scores, list) and r.probability_scores:
                    nlls.extend(-math.log(max(float(p), 1e-12)) for p in r.probability_scores)
                else:
                    raise ResearchInputValidationError(
                        f"Perplexity requires avg_neg_log_likelihood metadata or token probabilities on '{r.sample_id}'."
                    )
            return ComputedMetricResult(
                name="perplexity",
                value=math.exp(sum(nlls) / max(1, len(nlls))),
                unit="ppl",
                definition_version=self.definition_version,
                higher_is_better=False,
                sample_count=len(records),
            )

        scores: list[float] = []
        for r in records:
            if not isinstance(r.prediction, str) or not isinstance(r.ground_truth, str):
                raise ResearchInputValidationError(f"NLP text metric requires string prediction/ground_truth on '{r.sample_id}'.")
            ref_toks = r.ground_truth.strip().split()
            hyp_toks = r.prediction.strip().split()
            if self._name == "exact_match":
                scores.append(1.0 if r.prediction.strip() == r.ground_truth.strip() else 0.0)
            elif self._name in {"token_precision", "token_recall"}:
                common = sum((Counter(ref_toks) & Counter(hyp_toks)).values())
                denom = len(hyp_toks) if self._name == "token_precision" else len(ref_toks)
                scores.append(common / denom if denom else 0.0)
            elif self._name == "rouge":
                lcs = _lcs_length(ref_toks, hyp_toks)
                p = lcs / len(hyp_toks) if hyp_toks else 0.0
                rec = lcs / len(ref_toks) if ref_toks else 0.0
                scores.append((2 * p * rec / (p + rec)) if (p + rec) else 0.0)
            elif self._name == "bleu":
                # Smoothed corpus-average 1-to-4-gram BLEU without collapsing zero high-order n-grams completely
                if not hyp_toks:
                    scores.append(0.0)
                    continue
                bp = 1.0 if len(hyp_toks) > len(ref_toks) else math.exp(1 - len(ref_toks) / max(1, len(hyp_toks)))
                precisions: list[float] = []
                max_n = min(4, max(1, len(ref_toks)))
                for n in range(1, max_n + 1):
                    ref_ng = Counter(tuple(ref_toks[i:i + n]) for i in range(max(0, len(ref_toks) - n + 1)))
                    hyp_ng = Counter(tuple(hyp_toks[i:i + n]) for i in range(max(0, len(hyp_toks) - n + 1)))
                    overlap = sum((ref_ng & hyp_ng).values())
                    total = max(1, sum(hyp_ng.values()))
                    precisions.append((overlap + 1.0) / (total + 1.0))
                geo = math.exp(sum(math.log(p) for p in precisions) / len(precisions))
                scores.append(bp * geo)

        return ComputedMetricResult(
            name=self._name,
            value=sum(scores) / len(scores),
            unit="ratio",
            definition_version=self.definition_version,
            higher_is_better=True,
            sample_count=len(records),
            per_sample_scores=scores,
        )
