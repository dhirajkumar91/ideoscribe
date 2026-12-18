"""Evaluation pipeline generator honoring methodology metrics and test-holdout policy."""

from __future__ import annotations

import json
from typing import Any


def generate_evaluation_source(
    architecture_spec: dict[str, Any],
    *,
    framework: str,
    methodology: dict[str, Any] | None,
) -> str:
    """Generate evaluation code using approved methodology metrics and locked test access."""
    metrics = list((methodology or {}).get("evaluation_metrics") or architecture_spec.get("evaluation_metrics") or ["primary_metric"])
    baselines = list((methodology or {}).get("baseline_methods") or [])
    ablations = list((methodology or {}).get("ablation_studies") or [])

    return (
        f'"""Generated {framework} evaluation & ablation comparison pipeline."""\n\n'
        "from __future__ import annotations\n\n"
        "from typing import Any\n\n"
        "from src.data.pipeline import build_dataloaders\n\n"
        f"APPROVED_METRICS: list[str] = {json.dumps(metrics)}\n"
        f"METHODOLOGY_BASELINES: list[str] = {json.dumps(baselines)}\n"
        f"ABLATION_STUDIES: list[str] = {json.dumps(ablations)}\n\n\n"
        "def evaluate_predictions(\n"
        "    predictions: list[Any],\n"
        "    targets: list[Any],\n"
        "    *,\n"
        "    split_name: str = 'validation',\n"
        "    allow_final_test: bool = False,\n"
        ") -> dict[str, Any]:\n"
        '    """Compute structured evaluation output; never evaluates on training split by default."""\n'
        "    if split_name == 'train':\n"
        "        raise ValueError('Refusing default evaluation on training data.')\n"
        "    if split_name == 'test' and not allow_final_test:\n"
        "        raise ValueError('Test split is locked from iterative selection; pass allow_final_test=True only for final evaluation.')\n"
        "    loaders = build_dataloaders(allow_test_split=allow_final_test)\n"
        "    return {\n"
        "        'split_name': split_name,\n"
        "        'configured_metrics': list(APPROVED_METRICS),\n"
        "        'baselines_to_compare': list(METHODOLOGY_BASELINES),\n"
        "        'ablation_configurations': list(ABLATION_STUDIES),\n"
        "        'prediction_count': len(predictions),\n"
        "        'target_count': len(targets),\n"
        "        'split_sample_count': len(loaders.get(f'{split_name}_ids', [])),\n"
        "        'measured_scores': None,\n"
        "    }\n"
    )
