"""Multiple-comparison p-value adjustments (Holm-Bonferroni and Benjamini-Hochberg FDR)."""

from __future__ import annotations


def adjust_p_values(p_values: list[float], *, method: str = "holm") -> list[float]:
    if not p_values:
        return []
    m = len(p_values)
    clean = [max(0.0, min(1.0, float(p))) for p in p_values]
    if method == "none" or m == 1:
        return clean

    indexed = sorted(enumerate(clean), key=lambda item: item[1])
    adjusted = [1.0] * m

    if method == "holm":
        running_max = 0.0
        for rank_idx, (orig_idx, p) in enumerate(indexed):
            scaled = min(1.0, p * (m - rank_idx))
            running_max = max(running_max, scaled)
            adjusted[orig_idx] = running_max
        return adjusted

    if method == "benjamini_hochberg":
        running_min = 1.0
        for rank_idx in range(m - 1, -1, -1):
            orig_idx, p = indexed[rank_idx]
            scaled = min(1.0, p * m / (rank_idx + 1))
            running_min = min(running_min, scaled)
            adjusted[orig_idx] = running_min
        return adjusted

    raise ValueError(f"Unsupported multiple-testing correction method '{method}'.")
