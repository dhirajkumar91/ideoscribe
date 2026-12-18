"""Statistical hypothesis tests (Paired t, Independent Welch t, Wilcoxon, Mann-Whitney U, McNemar, Permutation)."""

from __future__ import annotations

import math
import random
from typing import Any

import numpy as np


def _normal_cdf(x: float) -> float:
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction evaluation for regularized incomplete beta I_x(a, b) (Numerical Recipes Lentz method)."""
    max_iter = 200
    eps = 3e-12
    fpmin = 1e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _student_t_p_value(t_stat: float, df: float, alternative: str = "two-sided") -> float:
    if df <= 0:
        return 1.0
    if math.isinf(abs(t_stat)):
        return 0.0
    x = df / (df + t_stat * t_stat)
    two_tail = _betainc(0.5 * df, 0.5, x)
    if alternative == "two-sided":
        return max(0.0, min(1.0, two_tail))
    one_tail = 0.5 * two_tail
    if alternative == "greater":
        return one_tail if t_stat >= 0 else 1.0 - one_tail
    return one_tail if t_stat <= 0 else 1.0 - one_tail


def paired_t_test(cand: list[float], base: list[float], *, alternative: str = "two-sided") -> dict[str, Any]:
    diffs = np.asarray(cand, dtype=float) - np.asarray(base, dtype=float)
    n = len(diffs)
    mean_d = float(np.mean(diffs))
    sd_d = float(np.std(diffs, ddof=1)) if n > 1 else 0.0
    se = sd_d / math.sqrt(n) if n > 0 else 0.0
    if se == 0.0:
        t_stat = 0.0 if mean_d == 0.0 else math.copysign(float("inf"), mean_d)
        p_val = 1.0 if mean_d == 0.0 else 0.0
    else:
        t_stat = mean_d / se
        p_val = _student_t_p_value(t_stat, n - 1, alternative=alternative)
    return {
        "test": "paired_t_test",
        "statistic": None if math.isinf(t_stat) else t_stat,
        "degrees_of_freedom": float(n - 1),
        "p_value": p_val,
        "mean_difference": mean_d,
        "sample_count": n,
    }


def independent_t_test(cand: list[float], base: list[float], *, alternative: str = "two-sided") -> dict[str, Any]:
    a = np.asarray(cand, dtype=float)
    b = np.asarray(base, dtype=float)
    n1, n2 = len(a), len(b)
    v1, v2 = float(np.var(a, ddof=1)), float(np.var(b, ddof=1))
    se_sq = v1 / n1 + v2 / n2
    diff = float(np.mean(a) - np.mean(b))
    if se_sq <= 0.0:
        return {
            "test": "independent_t_test",
            "statistic": 0.0,
            "degrees_of_freedom": float(n1 + n2 - 2),
            "p_value": 1.0 if diff == 0.0 else 0.0,
            "mean_difference": diff,
            "sample_count": n1 + n2,
        }
    t_stat = diff / math.sqrt(se_sq)
    num = se_sq ** 2
    den = ((v1 / n1) ** 2) / max(1, n1 - 1) + ((v2 / n2) ** 2) / max(1, n2 - 1)
    df = num / den if den > 0 else float(n1 + n2 - 2)
    return {
        "test": "independent_t_test",
        "statistic": t_stat,
        "degrees_of_freedom": df,
        "p_value": _student_t_p_value(t_stat, df, alternative=alternative),
        "mean_difference": diff,
        "sample_count": n1 + n2,
    }


def _average_ranks(values: list[float]) -> tuple[list[float], float]:
    """Return 1-based average ranks and tie correction sum T = sum(t^3 - t)."""
    indexed = sorted(enumerate(values), key=lambda x: x[1])
    ranks = [0.0] * len(values)
    tie_sum = 0.0
    i = 0
    while i < len(indexed):
        j = i + 1
        while j < len(indexed) and indexed[j][1] == indexed[i][1]:
            j += 1
        avg_r = 0.5 * ((i + 1) + j)
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_r
        t = j - i
        if t > 1:
            tie_sum += float(t ** 3 - t)
        i = j
    return ranks, tie_sum


def wilcoxon_signed_rank_test(cand: list[float], base: list[float], *, alternative: str = "two-sided") -> dict[str, Any]:
    diffs = [float(c) - float(b) for c, b in zip(cand, base) if abs(float(c) - float(b)) > 1e-15]
    n = len(diffs)
    if n == 0:
        return {
            "test": "wilcoxon_signed_rank",
            "statistic": 0.0,
            "p_value": 1.0,
            "sample_count": len(cand),
            "non_zero_pairs": 0,
        }
    abs_diffs = [abs(d) for d in diffs]
    ranks, tie_sum = _average_ranks(abs_diffs)
    w_plus = sum(r for r, d in zip(ranks, diffs) if d > 0)
    w_minus = sum(r for r, d in zip(ranks, diffs) if d < 0)
    mu = n * (n + 1) / 4.0
    var = (n * (n + 1) * (2 * n + 1) / 24.0) - (tie_sum / 48.0)
    sd = math.sqrt(max(1e-12, var))
    if alternative == "greater":
        z = (w_plus - mu - 0.5) / sd
        p_val = 1.0 - _normal_cdf(z)
    elif alternative == "less":
        z = (w_plus - mu + 0.5) / sd
        p_val = _normal_cdf(z)
    else:
        z = (abs(w_plus - mu) - 0.5) / sd if abs(w_plus - mu) > 0.5 else 0.0
        p_val = min(1.0, 2.0 * (1.0 - _normal_cdf(z)))
    return {
        "test": "wilcoxon_signed_rank",
        "statistic": float(min(w_plus, w_minus)),
        "w_plus": float(w_plus),
        "p_value": max(0.0, min(1.0, p_val)),
        "sample_count": len(cand),
        "non_zero_pairs": n,
    }


def mann_whitney_u_test(cand: list[float], base: list[float], *, alternative: str = "two-sided") -> dict[str, Any]:
    n1, n2 = len(cand), len(base)
    combined = list(cand) + list(base)
    ranks, tie_sum = _average_ranks(combined)
    r1 = sum(ranks[:n1])
    u1 = r1 - n1 * (n1 + 1) / 2.0
    u2 = n1 * n2 - u1
    n_tot = n1 + n2
    mu = n1 * n2 / 2.0
    var = (n1 * n2 / 12.0) * ((n_tot + 1.0) - tie_sum / max(1.0, n_tot * (n_tot - 1.0)))
    sd = math.sqrt(max(1e-12, var))
    if alternative == "greater":
        z = (u1 - mu) / sd
        p_val = 1.0 - _normal_cdf(z)
    elif alternative == "less":
        z = (u1 - mu) / sd
        p_val = _normal_cdf(z)
    else:
        z = abs(u1 - mu) / sd
        p_val = min(1.0, 2.0 * (1.0 - _normal_cdf(z)))
    return {
        "test": "mann_whitney_u",
        "statistic": float(u1),
        "u2": float(u2),
        "p_value": max(0.0, min(1.0, p_val)),
        "sample_count": n_tot,
    }


def mcnemar_test(cand_correct: list[bool], base_correct: list[bool]) -> dict[str, Any]:
    """Exact binomial McNemar when discordant pairs < 25, else continuity-corrected chi-square."""
    b = sum(1 for c, bs in zip(cand_correct, base_correct) if c and not bs)  # candidate better
    c = sum(1 for c, bs in zip(cand_correct, base_correct) if not c and bs)  # baseline better
    disc = b + c
    if disc == 0:
        return {"test": "mcnemar", "statistic": 0.0, "p_value": 1.0, "discordant_cand_better": 0, "discordant_base_better": 0, "sample_count": len(cand_correct)}
    if disc < 25:
        k = min(b, c)
        p_exact = 2.0 * sum(math.comb(disc, i) * (0.5 ** disc) for i in range(0, k + 1))
        return {
            "test": "mcnemar",
            "statistic": float(k),
            "p_value": min(1.0, p_exact),
            "method": "exact_binomial",
            "discordant_cand_better": b,
            "discordant_base_better": c,
            "sample_count": len(cand_correct),
        }
    chi2 = ((abs(b - c) - 1.0) ** 2) / disc
    # 1-df chi2 p-value == 2 * (1 - normal_cdf(sqrt(chi2)))
    p_val = min(1.0, 2.0 * (1.0 - _normal_cdf(math.sqrt(chi2))))
    return {
        "test": "mcnemar",
        "statistic": chi2,
        "p_value": p_val,
        "method": "continuity_corrected_chi2",
        "discordant_cand_better": b,
        "discordant_base_better": c,
        "sample_count": len(cand_correct),
    }


def permutation_test(
    cand: list[float],
    base: list[float],
    *,
    paired: bool,
    n_permutations: int = 500,
    seed: int = 42,
    alternative: str = "two-sided",
) -> dict[str, Any]:
    rng = random.Random(seed)
    a = np.asarray(cand, dtype=float)
    b = np.asarray(base, dtype=float)
    obs = float(np.mean(a) - np.mean(b))
    extreme = 0
    if paired:
        diffs = a - b
        n = len(diffs)
        for _ in range(n_permutations):
            signs = np.asarray([1.0 if rng.random() < 0.5 else -1.0 for _ in range(n)])
            perm_stat = float(np.mean(diffs * signs))
            if (alternative == "two-sided" and abs(perm_stat) >= abs(obs) - 1e-12) or (
                alternative == "greater" and perm_stat >= obs - 1e-12
            ) or (alternative == "less" and perm_stat <= obs + 1e-12):
                extreme += 1
    else:
        combined = list(a) + list(b)
        n1 = len(a)
        for _ in range(n_permutations):
            rng.shuffle(combined)
            perm_stat = float(np.mean(combined[:n1]) - np.mean(combined[n1:]))
            if (alternative == "two-sided" and abs(perm_stat) >= abs(obs) - 1e-12) or (
                alternative == "greater" and perm_stat >= obs - 1e-12
            ) or (alternative == "less" and perm_stat <= obs + 1e-12):
                extreme += 1
    p_val = (extreme + 1.0) / (n_permutations + 1.0)
    return {
        "test": "permutation_test",
        "statistic": obs,
        "p_value": p_val,
        "permutations": n_permutations,
        "sample_count": len(a) if paired else (len(a) + len(b)),
    }
