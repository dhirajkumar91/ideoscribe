"""Confounding and metric delta analyzer for controlled ablation studies."""

from __future__ import annotations

from typing import Any


def detect_ablation_confounders(
    *,
    baseline_cfg: dict[str, Any],
    variant_cfg: dict[str, Any],
    baseline_dataset_version_id: str,
    variant_dataset_version_id: str,
    baseline_split_id: str,
    variant_split_id: str,
) -> list[str]:
    """Flag uncontrolled confounding differences across training configs, seeds, or splits."""
    confounders: list[str] = []
    if variant_dataset_version_id != baseline_dataset_version_id:
        confounders.append("dataset_version_id differs from baseline")
    if variant_split_id != baseline_split_id:
        confounders.append("dataset_split_id differs from baseline")
    for field in ("optimizer", "learning_rate", "batch_size", "epoch_count", "random_seed", "framework"):
        if baseline_cfg.get(field) != variant_cfg.get(field):
            confounders.append(
                f"training parameter '{field}' changed ({baseline_cfg.get(field)!r} -> {variant_cfg.get(field)!r})"
            )
    if (baseline_cfg.get("training_config") or {}).get("preprocessing") != (variant_cfg.get("training_config") or {}).get("preprocessing"):
        confounders.append("preprocessing configuration changed")
    return confounders
