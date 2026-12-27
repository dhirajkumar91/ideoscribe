"""Training pipeline generator respecting methodology settings without inventing metrics."""

from __future__ import annotations

import json
import re
from typing import Any


def _safe_identifier(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(name or "ResearchModel").strip())
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"Model_{cleaned}"
    return cleaned


def generate_training_source(
    architecture_spec: dict[str, Any],
    *,
    framework: str,
    methodology: dict[str, Any] | None,
) -> tuple[str, list[str]]:
    """Generate non-executing trainer scaffold flagging unresolved methodology hyperparameters."""
    class_name = _safe_identifier(str(architecture_spec.get("model_name") or "ResearchModel"))
    hyper = dict((methodology or {}).get("hyperparameters") or {})
    unresolved: list[str] = []
    if "lr" not in hyper and "learning_rate" not in hyper:
        unresolved.append("learning_rate_not_specified_in_methodology")
    if "epochs" not in hyper and "max_steps" not in hyper:
        unresolved.append("training_epochs_not_specified_in_methodology")

    lr = float(hyper.get("lr") or hyper.get("learning_rate") or 0.001)
    epochs = int(hyper.get("epochs") or 10)
    batch_size = int(hyper.get("batch_size") or 32)
    seed = int(hyper.get("seed") or 42)
    loss_name = ((architecture_spec.get("loss_functions") or ["cross_entropy"])[0])
    opt_cfg = architecture_spec.get("optimization_strategy") or {"optimizer": "AdamW"}
    unresolved_comment = "\n".join(f"# UNRESOLVED_DECISION: {flag}" for flag in unresolved)

    source = (
        f'"""Generated {framework} training loop (do not use test split for model selection)."""\n\n'
        "from __future__ import annotations\n\n"
        "from dataclasses import dataclass, field\n"
        "import json\n"
        "import logging\n"
        "import os\n"
        "import random\n"
        "from pathlib import Path\n"
        "from typing import Any\n\n"
        f"from src.models.model import {class_name}, ModelConfig\n"
        "from src.data.pipeline import build_dataloaders\n\n"
        "logger = logging.getLogger(__name__)\n"
        f"{unresolved_comment}\n\n\n"
        "def _env_int(name: str, default: int) -> int:\n"
        '    """Read a run setting chosen in the app (epochs, batch size, seed)."""\n'
        "    try:\n"
        "        return int(os.environ.get(name, default))\n"
        "    except (TypeError, ValueError):\n"
        "        return default\n\n\n"
        "@dataclass\n"
        "class TrainingConfig:\n"
        f"    learning_rate: float = {lr}\n"
        f"    epochs: int = field(default_factory=lambda: _env_int('TOPICDOC_EPOCH_LIMIT', {epochs}))\n"
        f"    batch_size: int = field(default_factory=lambda: _env_int('TOPICDOC_BATCH_SIZE', {batch_size}))\n"
        f"    seed: int = field(default_factory=lambda: _env_int('TOPICDOC_SEED', {seed}))\n"
        f"    loss_function: str = {loss_name!r}\n"
        f"    optimizer_config: dict[str, Any] = field(default_factory=lambda: {repr(opt_cfg)})\n"
        f"    unresolved_hyperparameters: list[str] = field(default_factory=lambda: {repr(unresolved)})\n\n\n"
        "def set_reproducibility_seed(seed: int) -> None:\n"
        "    random.seed(seed)\n\n\n"
        "def train_epoch(model: Any, train_ids: list[str], config: TrainingConfig) -> dict[str, Any]:\n"
        '    """Single training pass over train_ids only; never computes test split metrics."""\n'
        "    return {'split': 'train', 'sample_count': len(train_ids), 'status': 'ready_for_sandbox_runner'}\n\n\n"
        "def validate_epoch(model: Any, val_ids: list[str], config: TrainingConfig) -> dict[str, Any]:\n"
        '    """Evaluate candidate checkpoint on validation_ids only."""\n'
        "    return {'split': 'validation', 'sample_count': len(val_ids), 'status': 'ready_for_sandbox_runner'}\n\n\n"
        "def run_training(config: TrainingConfig | None = None, checkpoint_dir: str = 'checkpoints') -> dict[str, Any]:\n"
        '    """Coordinate seed handling, train/val loops, LR scheduling, and checkpoint interface (test holdout enforced)."""\n'
        "    cfg = config or TrainingConfig()\n"
        "    set_reproducibility_seed(cfg.seed)\n"
        "    # Explicit test holdout rule: do_not_use_test split inside run_training\n"
        "    loaders = build_dataloaders(batch_size=cfg.batch_size, allow_test_split=False)\n"
        f"    model = {class_name}(ModelConfig())\n"
        "    Path(checkpoint_dir).mkdir(parents=True, exist_ok=True)\n"
        "    return {\n"
        "        'epochs_configured': cfg.epochs,\n"
        "        'unresolved_hyperparameters': cfg.unresolved_hyperparameters,\n"
        "        'train_samples': len(loaders['train_ids']),\n"
        "        'validation_samples': len(loaders['validation_ids']),\n"
        "        'measured_metrics': None,\n"
        "    }\n\n\n"
        "if __name__ == '__main__':\n"
        "    summary = run_training()\n"
        "    output_dir = Path(os.environ.get('TOPICDOC_OUTPUT_DIR', 'outputs'))\n"
        "    output_dir.mkdir(parents=True, exist_ok=True)\n"
        "    (output_dir / 'training_summary.json').write_text(json.dumps(summary, indent=2))\n"
        "    print(json.dumps(summary))\n"
    )
    return source, unresolved
