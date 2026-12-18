"""Hyperparameter optimization search-space strategies: Grid, Random, Bayesian Surrogate, Successive Halving, Hyperband."""

from __future__ import annotations

import itertools
import math
import random
from typing import Any

from research_core.services.evaluation.schemas import SearchParameterSpec


def _grid_values_for_param(spec: SearchParameterSpec, *, max_points: int = 4) -> list[Any]:
    if spec.param_type == "categorical":
        return list(spec.choices[:max_points])
    assert spec.low is not None and spec.high is not None
    if spec.param_type == "int":
        span = int(spec.high) - int(spec.low)
        step = max(1, span // max(1, max_points - 1))
        vals = list(range(int(spec.low), int(spec.high) + 1, step))
        return vals[:max_points]
    # float
    pts = []
    for i in range(max_points):
        frac = i / max(1, max_points - 1)
        if spec.log_scale:
            v = math.exp(math.log(spec.low) + frac * (math.log(spec.high) - math.log(spec.low)))
        else:
            v = spec.low + frac * (spec.high - spec.low)
        pts.append(round(v, 8))
    return pts


def _sample_param(spec: SearchParameterSpec, rng: random.Random) -> Any:
    if spec.param_type == "categorical":
        return rng.choice(spec.choices)
    assert spec.low is not None and spec.high is not None
    if spec.param_type == "int":
        return rng.randint(int(spec.low), int(spec.high))
    if spec.log_scale:
        val = math.exp(rng.uniform(math.log(spec.low), math.log(spec.high)))
        return round(val, 8)
    return round(rng.uniform(float(spec.low), float(spec.high)), 8)


def _passes_condition(spec: SearchParameterSpec, candidate: dict[str, Any]) -> bool:
    if not spec.condition:
        return True
    for key, req_val in spec.condition.items():
        if candidate.get(key) != req_val:
            return False
    return True


def generate_candidate_trials(
    *,
    strategy: str,
    search_space: list[SearchParameterSpec],
    budget: int,
    direction: str = "maximize",
    prior_trials: list[dict[str, Any]] | None = None,
    base_epochs: int = 10,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Generate bounded, deterministic HPO trial configurations without executing any code."""
    rng = random.Random(seed)
    budget = max(1, min(50, int(budget)))
    candidates: list[dict[str, Any]] = []

    if strategy == "grid_search":
        axes = [_grid_values_for_param(p) for p in search_space]
        for combo in itertools.product(*axes):
            if len(candidates) >= budget:
                break
            cfg = {}
            for p, val in zip(search_space, combo):
                if _passes_condition(p, cfg):
                    cfg[p.name] = val
            candidates.append({"params": cfg, "rung_epoch_limit": base_epochs, "bracket": 0})
        return candidates

    if strategy in {"random_search", "bayesian_optimization"}:
        # Random pool + optional KDE/distance-weighted Bayesian acquisition around best prior trials
        pool_size = budget * 6 if (strategy == "bayesian_optimization" and prior_trials) else budget
        pool: list[dict[str, Any]] = []
        for _ in range(pool_size):
            cfg: dict[str, Any] = {}
            for p in search_space:
                if _passes_condition(p, cfg):
                    cfg[p.name] = _sample_param(p, rng)
            pool.append(cfg)

        completed = [t for t in (prior_trials or []) if t.get("objective_value") is not None]
        if strategy == "bayesian_optimization" and completed:
            best_trial = (
                max(completed, key=lambda t: float(t["objective_value"]))
                if direction == "maximize"
                else min(completed, key=lambda t: float(t["objective_value"]))
            )
            best_params = best_trial.get("params") or {}

            def _score_candidate(cand: dict[str, Any]) -> float:
                # Balance proximity to best observed trial with novelty distance from evaluated points
                dist_to_best = 0.0
                for p in search_space:
                    if p.name not in cand or p.name not in best_params:
                        continue
                    if p.param_type == "categorical":
                        dist_to_best += 0.0 if cand[p.name] == best_params[p.name] else 1.0
                    else:
                        span = max(1e-9, float(p.high or 1) - float(p.low or 0))
                        dist_to_best += abs(float(cand[p.name]) - float(best_params[p.name])) / span
                return -dist_to_best + rng.uniform(0.0, 0.15)

            pool.sort(key=_score_candidate, reverse=True)

        for cfg in pool[:budget]:
            candidates.append({"params": cfg, "rung_epoch_limit": base_epochs, "bracket": 0})
        return candidates

    # Successive Halving / Hyperband multi-fidelity epoch rungs
    rungs = [max(1, base_epochs // 4), max(2, base_epochs // 2), base_epochs] if strategy == "hyperband" else [max(1, base_epochs // 2), base_epochs]
    for idx in range(budget):
        cfg = {}
        for p in search_space:
            if _passes_condition(p, cfg):
                cfg[p.name] = _sample_param(p, rng)
        rung_idx = idx % len(rungs)
        candidates.append({
            "params": cfg,
            "rung_epoch_limit": rungs[rung_idx],
            "bracket": rung_idx,
        })
    return candidates
