"""Bootstrap confidence intervals and Wilson score intervals for proportions."""

from __future__ import annotations

import math
import random
from typing import Any

import numpy as np


def bootstrap_confidence_interval(
    values: list[float],
    *,
    alpha: float = 0.05,
    n_bootstrap: int = 500,
    seed: int = 42,
) -> dict[str, Any]:
    arr = np.asarray(values, dtype=float)
    n = len(arr)
    rng = random.Random(seed)
    means = []
    for _ in range(n_bootstrap):
        sample = [float(arr[rng.randrange(n)]) for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    low_idx = max(0, min(n_bootstrap - 1, int(math.floor((alpha / 2.0) * n_bootstrap))))
    high_idx = max(0, min(n_bootstrap - 1, int(math.ceil((1.0 - alpha / 2.0) * n_bootstrap)) - 1))
    return {
        "method": "bootstrap_percentile",
        "estimate": float(np.mean(arr)),
        "lower": means[low_idx],
        "upper": means[high_idx],
        "confidence_level": 1.0 - alpha,
        "n_bootstrap": n_bootstrap,
    }


def wilson_proportion_interval(successes: int, total: int, *, z: float = 1.959963984540054) -> dict[str, Any]:
    if total <= 0:
        return {"method": "wilson_score", "estimate": 0.0, "lower": 0.0, "upper": 0.0, "total": 0}
    p_hat = successes / total
    denom = 1.0 + (z * z) / total
    center = (p_hat + (z * z) / (2.0 * total)) / denom
    margin = (z * math.sqrt((p_hat * (1.0 - p_hat) + (z * z) / (4.0 * total)) / total)) / denom
    return {
        "method": "wilson_score",
        "estimate": p_hat,
        "lower": max(0.0, center - margin),
        "upper": min(1.0, center + margin),
        "total": total,
    }
