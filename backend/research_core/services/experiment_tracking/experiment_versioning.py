"""Immutable experiment configuration versioning and structured diffing."""

from __future__ import annotations

from typing import Any

from research_core.services.experiment_tracking.experiment_config import compute_config_sha256


def build_config_version_record(
    *,
    experiment_id: str,
    owner_id: str,
    project_id: str,
    version_number: int,
    parent_version_id: str | None,
    configuration: dict[str, Any],
    change_summary: str,
) -> dict[str, Any]:
    config_sha = compute_config_sha256(configuration)
    return {
        "experiment_id": experiment_id,
        "owner_id": owner_id,
        "project_id": project_id,
        "version_number": version_number,
        "parent_version_id": parent_version_id,
        "configuration_json": dict(configuration),
        "config_sha256": config_sha,
        "change_summary": change_summary,
        "architecture_version_id": configuration["architecture_version_id"],
        "code_generation_version_id": configuration["code_generation_version_id"],
        "dataset_version_id": configuration["dataset_version_id"],
        "dataset_split_id": configuration["dataset_split_id"],
        "environment_id": configuration["environment_id"],
        "methodology_version": configuration.get("methodology_version"),
    }


def diff_configurations(
    base_config: dict[str, Any],
    target_config: dict[str, Any],
    *,
    prefix: str = "",
) -> dict[str, Any]:
    """Compute a deterministic field-level diff between two immutable config snapshots."""
    changed: list[dict[str, Any]] = []
    all_keys = sorted(set(base_config.keys()) | set(target_config.keys()))
    for key in all_keys:
        path = f"{prefix}.{key}" if prefix else key
        left = base_config.get(key)
        right = target_config.get(key)
        if left == right:
            continue
        if isinstance(left, dict) and isinstance(right, dict):
            nested = diff_configurations(left, right, prefix=path)
            changed.extend(nested["changes"])
        else:
            changed.append({"field": path, "from": left, "to": right})
    return {
        "identical": len(changed) == 0,
        "change_count": len(changed),
        "changes": changed,
    }
