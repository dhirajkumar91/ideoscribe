"""Descriptive experiment and run comparison (strictly non-ranking; flags incompatible splits)."""

from __future__ import annotations

from typing import Any


def compare_experiment_entries(
    entries: list[dict[str, Any]],
    *,
    metric_names: list[str] | None = None,
) -> dict[str, Any]:
    """Compare selected experiments/runs descriptively without ranking or claiming statistical significance."""
    split_ids = {e.get("dataset_split_id") for e in entries if e.get("dataset_split_id")}
    dataset_version_ids = {e.get("dataset_version_id") for e in entries if e.get("dataset_version_id")}
    eval_splits_seen = {
        m.get("dataset_split")
        for e in entries
        for m in (e.get("metrics") or [])
        if m.get("dataset_split")
    }

    compatibility_warnings: list[str] = []
    if len(dataset_version_ids) > 1:
        compatibility_warnings.append(
            "Selected runs use different dataset versions; numeric metrics are not directly equivalent."
        )
    if len(split_ids) > 1:
        compatibility_warnings.append(
            "Selected runs use different dataset split IDs; cross-split comparisons are incompatible and flagged."
        )
    if len(eval_splits_seen) > 1:
        compatibility_warnings.append(
            f"Recorded metrics span multiple evaluation splits ({sorted(eval_splits_seen)}); compare only matching splits."
        )

    observed_metric_keys = sorted(
        {
            (m["metric_name"], m.get("dataset_split", ""))
            for e in entries
            for m in (e.get("metrics") or [])
        }
    )
    requested = set(metric_names or [])
    if requested:
        observed_metric_keys = [pair for pair in observed_metric_keys if pair[0] in requested]

    metric_matrix: list[dict[str, Any]] = []
    for metric_name, split_name in observed_metric_keys:
        values: dict[str, Any] = {}
        for entry in entries:
            key = entry.get("run_id") or entry["experiment_id"]
            matches = [
                m
                for m in (entry.get("metrics") or [])
                if m["metric_name"] == metric_name and m.get("dataset_split", "") == split_name
            ]
            if not matches:
                values[key] = None
            else:
                latest = matches[-1]
                values[key] = {
                    "value": latest["metric_value"],
                    "unit": latest.get("metric_unit") or "",
                    "verification_status": latest.get("verification_status"),
                    "source_type": latest.get("source_type"),
                }
        metric_matrix.append({
            "metric_name": metric_name,
            "dataset_split": split_name,
            "values_by_target": values,
        })

    rows = []
    for entry in entries:
        cfg = entry.get("configuration") or {}
        rows.append({
            "experiment_id": entry["experiment_id"],
            "experiment_name": entry.get("experiment_name"),
            "run_id": entry.get("run_id"),
            "run_number": entry.get("run_number"),
            "status": entry.get("status"),
            "config_version_number": entry.get("config_version_number"),
            "config_sha256": entry.get("config_sha256"),
            "framework": cfg.get("framework"),
            "optimizer": cfg.get("optimizer"),
            "learning_rate": cfg.get("learning_rate"),
            "batch_size": cfg.get("batch_size"),
            "epoch_count": cfg.get("epoch_count"),
            "random_seed": cfg.get("random_seed"),
            "hyperparameters": cfg.get("hyperparameters") or {},
            "architecture_version_id": entry.get("architecture_version_id"),
            "code_generation_version_id": entry.get("code_generation_version_id"),
            "dataset_version_id": entry.get("dataset_version_id"),
            "dataset_split_id": entry.get("dataset_split_id"),
            "environment_id": entry.get("environment_id"),
            "duration_seconds": entry.get("duration_seconds"),
            "resource_summary": entry.get("resource_summary") or {},
        })

    return {
        "target_count": len(entries),
        "comparable_conditions": len(compatibility_warnings) == 0,
        "compatibility_warnings": compatibility_warnings,
        "targets": rows,
        "metric_matrix": metric_matrix,
        "note": "Descriptive comparison only; automated ranking and statistical significance testing belong to Phase 8.",
    }
