"""Dataset pipeline generator preserving approved DatasetVersion and DatasetSplit manifests."""

from __future__ import annotations

import json
from typing import Any


def generate_dataset_pipeline_source(
    *,
    framework: str,
    dataset_version: dict[str, Any] | None,
    dataset_split: dict[str, Any] | None,
    methodology: dict[str, Any] | None,
) -> str:
    """Generate split-safe dataset loader code using configured storage_uri references (no host paths)."""
    storage_uri = (dataset_version or {}).get("storage_uri") or "local://dataset/unassigned"
    version_id = (dataset_version or {}).get("id") or "unassigned"
    preprocessing_steps = (methodology or {}).get("data_preprocessing") or []
    split_assignments = (dataset_split or {}).get("split_assignments") or {"train": [], "validation": [], "test": []}
    split_seed = (dataset_split or {}).get("random_seed", 42)
    split_id = (dataset_split or {}).get("id") or "unassigned"

    return (
        f'"""Generated dataset loading pipeline for framework={framework}."""\n\n'
        "from __future__ import annotations\n\n"
        "from dataclasses import dataclass\n"
        "from typing import Any\n\n\n"
        "@dataclass(frozen=True)\n"
        "class DatasetPipelineConfig:\n"
        f"    dataset_version_id: str = {version_id!r}\n"
        f"    dataset_storage_uri: str = {storage_uri!r}\n"
        f"    approved_split_id: str = {split_id!r}\n"
        f"    split_seed: int = {int(split_seed)}\n"
        f"    preprocessing_steps: tuple[str, ...] = {tuple(str(s) for s in preprocessing_steps)!r}\n\n\n"
        "SPLIT_MANIFEST: dict[str, Any] = "
        + json.dumps({
            "split_id": split_id,
            "random_seed": split_seed,
            "split_assignments": split_assignments,
            "test_holdout_policy": "NEVER mix train, validation, and test record IDs.",
        }, indent=4)
        + "\n\n\n"
        "def resolve_split_record_ids(split_name: str) -> list[str]:\n"
        '    """Return immutable record identifiers for train, validation, or held-out test."""\n'
        "    if split_name not in {'train', 'validation', 'test'}:\n"
        "        raise ValueError(f'Unknown split: {split_name}')\n"
        "    return list(SPLIT_MANIFEST['split_assignments'].get(split_name, []))\n\n\n"
        "def build_dataloaders(batch_size: int = 32, *, allow_test_split: bool = False) -> dict[str, Any]:\n"
        '    """Construct non-leaking train/validation loaders from project storage references."""\n'
        "    cfg = DatasetPipelineConfig()\n"
        "    loaders: dict[str, Any] = {\n"
        "        'storage_uri': cfg.dataset_storage_uri,\n"
        "        'train_ids': resolve_split_record_ids('train'),\n"
        "        'validation_ids': resolve_split_record_ids('validation'),\n"
        "        'batch_size': int(batch_size),\n"
        "    }\n"
        "    if allow_test_split:\n"
        "        loaders['test_ids'] = resolve_split_record_ids('test')\n"
        "    return loaders\n"
    )
