"""Effect size estimators: Cohen's d, Hedges' g, and non-parametric Cliff's delta."""

from __future__ import annotations

import math
from typing import Any

import numpy as np


def compute_effect_sizes(cand: list[float], base: list[float], *, paired: bool = False) -> dict[str, Any]:
    a = np.asarray(cand, dtype=float)
    b = np.asarray(base, dtype=float)
    n1, n2 = len(a), len(b)

    if paired and n1 == n2 and n1 > 1:
        diffs = a - b
        sd_diff = float(np.std(diffs, ddof=1))
        cohens_d = float(np.mean(diffs) / sd_diff) if sd_diff > 0 else 0.0
    else:
        v1 = float(np.var(a, ddof=1)) if n1 > 1 else 0.0
        v2 = float(np.var(b, ddof=1)) if n2 > 1 else 0.0
        pooled_sd = math.sqrt(((n1 - 1) * v1 + (n2 - 1) * v2) / max(1, n1 + n2 - 2))
        cohens_d = float((np.mean(a) - np.mean(b)) / pooled_sd) if pooled_sd > 0 else 0.0

    df = max(2, (n1 - 1) if paired else (n1 + n2 - 2))
    correction = 1.0 - (3.0 / max(1.0, 4.0 * df - 1.0))
    hedges_g = cohens_d * correction

    # Non-parametric Cliff's delta in [-1, 1]
    greater = 0
    less = 0
    for x in a:
        for y in b:
            if x > y:
                greater += 1
            elif x < y:
                less += 1
    cliffs_delta = (greater - less) / max(1, n1 * n2)

    abs_d = abs(cohens_d)
    magnitude = "negligible" if abs_d < 0.2 else ("small" if abs_d < 0.5 else ("medium" if abs_d < 0.8 else "large"))
    return {
        "cohens_d": cohens_d,
        "hedges_g": hedges_g,
        "cliffs_delta": float(cliffs_delta),
        "magnitude_label": magnitude,
    }
