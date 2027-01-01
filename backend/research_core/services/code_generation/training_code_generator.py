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
    task_type: str | None = None,
) -> tuple[str, list[str]]:
    """Generate task-appropriate training source (tabular, audio_classification, or speech_recognition)."""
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

    if framework.lower() == "pytorch":
        from research_core.services.code_generation.audio_code_generator import (
            generate_audio_classification_trainer_source,
            generate_speech_recognition_trainer_source,
        )

        eff_task = str(task_type or "").strip().lower()
        if eff_task == "audio_classification":
            return (
                generate_audio_classification_trainer_source(
                    class_name=class_name,
                    lr=lr,
                    epochs=epochs,
                    batch_size=batch_size,
                    seed=seed,
                    unresolved=unresolved,
                    opt_cfg=opt_cfg,
                ),
                unresolved,
            )
        if eff_task == "speech_recognition":
            return (
                generate_speech_recognition_trainer_source(
                    class_name=class_name,
                    lr=lr,
                    epochs=epochs,
                    batch_size=batch_size,
                    seed=seed,
                    unresolved=unresolved,
                    opt_cfg=opt_cfg,
                ),
                unresolved,
            )
        source = (
            '"""Generated pytorch training loop (do not use test split for model selection)."""\n\n'
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass, field\n"
            "import hashlib\n"
            "import json\n"
            "import logging\n"
            "import os\n"
            "import random\n"
            "import time\n"
            "from pathlib import Path\n"
            "from typing import Any\n\n"
            "import numpy as np\n"
            "import torch\n"
            "import torch.nn as nn\n\n"
            f"from src.models.model import {class_name}, ModelConfig\n"
            "from src.data.pipeline import DatasetPipelineConfig, build_dataloaders, load_split_records\n\n"
            "logger = logging.getLogger(__name__)\n"
            f"{unresolved_comment}\n\n\n"
            "def _env_int(name: str, default: int) -> int:\n"
            "    try:\n"
            "        return int(os.environ.get(name, default))\n"
            "    except (TypeError, ValueError):\n"
            "        return default\n\n\n"
            "def _env_float(name: str, default: float) -> float:\n"
            "    try:\n"
            "        val = os.environ.get(name, '').strip()\n"
            "        return float(val) if val else default\n"
            "    except (TypeError, ValueError):\n"
            "        return default\n\n\n"
            "@dataclass\n"
            "class TrainingConfig:\n"
            f"    learning_rate: float = field(default_factory=lambda: _env_float('TOPICDOC_LEARNING_RATE', {lr}))\n"
            f"    epochs: int = field(default_factory=lambda: _env_int('TOPICDOC_EPOCH_LIMIT', {epochs}))\n"
            f"    batch_size: int = field(default_factory=lambda: _env_int('TOPICDOC_BATCH_SIZE', {batch_size}))\n"
            f"    seed: int = field(default_factory=lambda: _env_int('TOPICDOC_SEED', {seed}))\n"
            f"    loss_function: str = {loss_name!r}\n"
            f"    optimizer_config: dict[str, Any] = field(default_factory=lambda: {repr(opt_cfg)})\n"
            f"    unresolved_hyperparameters: list[str] = field(default_factory=lambda: {repr(unresolved)})\n\n\n"
            "def set_reproducibility_seed(seed: int) -> None:\n"
            "    random.seed(seed)\n"
            "    np.random.seed(seed % (2**32 - 1))\n"
            "    torch.manual_seed(seed)\n"
            "    if torch.cuda.is_available():\n"
            "        torch.cuda.manual_seed_all(seed)\n\n\n"
            "def _sha256_file(path: Path) -> str:\n"
            "    return hashlib.sha256(path.read_bytes()).hexdigest()\n\n\n"
            "def _infer_task(loss_name: str, labels: list[Any]) -> str:\n"
            "    low = str(loss_name or '').lower()\n"
            "    if any(k in low for k in ('mse', 'mae', 'l1', 'huber', 'smooth_l1')):\n"
            "        return 'regression'\n"
            "    return 'classification'\n\n\n"
            "def _build_wrapped_model(base: nn.Module, in_dim: int, out_dim: int) -> nn.Module:\n"
            "    class _RunnerModel(nn.Module):\n"
            "        def __init__(self) -> None:\n"
            "            super().__init__()\n"
            "            self.backbone = base\n"
            "            self.in_adapter: nn.Module | None = None\n"
            "            self.out_head: nn.Module | None = None\n"
            "            self._in_dim = in_dim\n"
            "            self._out_dim = out_dim\n\n"
            "        def _ensure_heads(self, x: torch.Tensor) -> torch.Tensor:\n"
            "            try:\n"
            "                h = self.backbone(x)\n"
            "            except RuntimeError:\n"
            "                # Adapt raw feature dim to the first Linear layer width when needed\n"
            "                first_lin = next((m for m in self.backbone.modules() if isinstance(m, nn.Linear)), None)\n"
            "                target_in = first_lin.in_features if first_lin is not None else self._in_dim\n"
            "                if self.in_adapter is None:\n"
            "                    self.in_adapter = nn.Linear(self._in_dim, target_in).to(x.device)\n"
            "                h = self.backbone(self.in_adapter(x))\n"
            "            if h.dim() > 2:\n"
            "                h = h.mean(dim=1)\n"
            "            if h.shape[-1] != self._out_dim:\n"
            "                if self.out_head is None:\n"
            "                    self.out_head = nn.Linear(h.shape[-1], self._out_dim).to(h.device)\n"
            "                h = self.out_head(h)\n"
            "            return h\n\n"
            "        def forward(self, x: torch.Tensor) -> torch.Tensor:\n"
            "            return self._ensure_heads(x)\n\n"
            "    return _RunnerModel()\n\n\n"
            "def _build_optimizer(model: nn.Module, cfg: TrainingConfig) -> torch.optim.Optimizer:\n"
            "    opt_name = str(os.environ.get('TOPICDOC_OPTIMIZER') or (cfg.optimizer_config or {}).get('optimizer') or 'AdamW').strip().lower()\n"
            "    if opt_name == 'sgd':\n"
            "        return torch.optim.SGD(model.parameters(), lr=cfg.learning_rate, momentum=0.9)\n"
            "    if opt_name == 'adam':\n"
            "        return torch.optim.Adam(model.parameters(), lr=cfg.learning_rate)\n"
            "    return torch.optim.AdamW(model.parameters(), lr=cfg.learning_rate)\n\n\n"
            "def train_epoch(model: Any, loader_batches: list[tuple[torch.Tensor, torch.Tensor]], optimizer: Any, criterion: Any) -> float:\n"
            '    """Single training pass over train split only; never uses test split."""\n'
            "    model.train(True)\n"
            "    losses: list[float] = []\n"
            "    for bx, by in loader_batches:\n"
            "        optimizer.zero_grad()\n"
            "        out = model(bx)\n"
            "        loss = criterion(out, by)\n"
            "        if not torch.isfinite(loss):\n"
            "            raise RuntimeError('Non-finite training loss encountered (NaN/Inf).')\n"
            "        loss.backward()\n"
            "        optimizer.step()\n"
            "        losses.append(float(loss.detach().cpu().item()))\n"
            "    return float(sum(losses) / max(1, len(losses)))\n\n\n"
            "def validate_epoch(model: Any, bx: torch.Tensor, by: torch.Tensor, criterion: Any) -> tuple[float, torch.Tensor]:\n"
            '    """Evaluate candidate checkpoint on validation split only."""\n'
            "    model.train(False)\n"
            "    with torch.no_grad():\n"
            "        out = model(bx)\n"
            "        loss = criterion(out, by)\n"
            "    return float(loss.detach().cpu().item()), out.detach().cpu()\n\n\n"
            "def run_training(\n"
            "    config: TrainingConfig | None = None,\n"
            "    output_dir: str | Path | None = None,\n"
            "    dataset_dir: str | Path | None = None,\n"
            ") -> dict[str, Any]:\n"
            '    """Execute real train/validation loop, save checkpoint, predictions.jsonl, and execution_manifest.json."""\n'
            "    started = time.monotonic()\n"
            "    cfg = config or TrainingConfig()\n"
            "    set_reproducibility_seed(cfg.seed)\n"
            "    out_root = Path(output_dir or os.environ.get('TOPICDOC_OUTPUT_DIR', 'outputs'))\n"
            "    out_root.mkdir(parents=True, exist_ok=True)\n"
            "    ckpt_dir = out_root / 'checkpoints'\n"
            "    ckpt_dir.mkdir(parents=True, exist_ok=True)\n"
            "    # Explicit test holdout rule: do_not_use_test split inside run_training\n"
            "    _ = build_dataloaders(batch_size=cfg.batch_size, allow_test_split=False)\n"
            "    data = load_split_records(dataset_dir=dataset_dir, allow_test_split=False)\n"
            "    train_rows = data['train']\n"
            "    val_rows = data['validation']\n"
            "    feature_keys = data['feature_keys']\n"
            "    if not train_rows or not val_rows or not feature_keys:\n"
            "        summary = {\n"
            "            'status': 'unsupported_or_incomplete_data',\n"
            "            'train_samples': len(train_rows),\n"
            "            'validation_samples': len(val_rows),\n"
            "            'numeric_feature_count': len(feature_keys),\n"
            "            'epochs_configured': cfg.epochs,\n"
            "            'unresolved_hyperparameters': cfg.unresolved_hyperparameters,\n"
            "            'measured_metrics': None,\n"
            "        }\n"
            "        (out_root / 'training_summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')\n"
            "        raise RuntimeError(\n"
            "            f'Dataset lacks runnable numeric features or non-empty train/validation splits '\n"
            "            f'(train={len(train_rows)}, validation={len(val_rows)}, features={len(feature_keys)}).'\n"
            "        )\n\n"
            "    labeled_train = [r for r in train_rows if r['label'] is not None and str(r['label']).strip() != '']\n"
            "    labeled_val = [r for r in val_rows if r['label'] is not None and str(r['label']).strip() != '']\n"
            "    if not labeled_train or not labeled_val:\n"
            "        raise RuntimeError('Missing labels in train or validation split.')\n\n"
            "    task = _infer_task(cfg.loss_function, [r['label'] for r in labeled_train])\n"
            "    x_train = torch.tensor([r['features'] for r in labeled_train], dtype=torch.float32)\n"
            "    x_val = torch.tensor([r['features'] for r in labeled_val], dtype=torch.float32)\n\n"
            "    # Standardize using train split statistics only (zero leakage)\n"
            "    mean = x_train.mean(dim=0, keepdim=True)\n"
            "    std = x_train.std(dim=0, keepdim=True, unbiased=False).clamp(min=1e-6)\n"
            "    x_train = (x_train - mean) / std\n"
            "    x_val = (x_val - mean) / std\n\n"
            "    label_to_idx: dict[str, int] = {}\n"
            "    idx_to_label: dict[int, str] = {}\n"
            "    if task == 'regression':\n"
            "        y_train = torch.tensor([[float(r['label'])] for r in labeled_train], dtype=torch.float32)\n"
            "        y_val = torch.tensor([[float(r['label'])] for r in labeled_val], dtype=torch.float32)\n"
            "        out_dim = 1\n"
            "        criterion: nn.Module = nn.MSELoss()\n"
            "    else:\n"
            "        classes = sorted({str(r['label']).strip() for r in labeled_train})\n"
            "        label_to_idx = {c: i for i, c in enumerate(classes)}\n"
            "        idx_to_label = {i: c for c, i in label_to_idx.items()}\n"
            "        unknown_val = [str(r['label']).strip() for r in labeled_val if str(r['label']).strip() not in label_to_idx]\n"
            "        if unknown_val:\n"
            "            raise RuntimeError(f'Validation split contains unseen class label(s): {sorted(set(unknown_val))}')\n"
            "        y_train = torch.tensor([label_to_idx[str(r['label']).strip()] for r in labeled_train], dtype=torch.long)\n"
            "        y_val = torch.tensor([label_to_idx[str(r['label']).strip()] for r in labeled_val], dtype=torch.long)\n"
            "        out_dim = len(classes)\n"
            "        criterion = nn.CrossEntropyLoss()\n\n"
            "    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')\n"
            f"    backbone = {class_name}(ModelConfig()).to(device)\n"
            "    model = _build_wrapped_model(backbone, x_train.shape[1], out_dim).to(device)\n"
            "    # Materialize any lazy adapter/head before building optimizer\n"
            "    with torch.no_grad():\n"
            "        _ = model(x_train[:min(2, len(x_train))].to(device))\n"
            "    optimizer = _build_optimizer(model, cfg)\n\n"
            "    total_params = sum(p.numel() for p in model.parameters())\n"
            "    best_val_loss = float('inf')\n"
            "    best_epoch = 0\n"
            "    best_ckpt = ckpt_dir / 'best_model.pt'\n"
            "    history: list[dict[str, Any]] = []\n"
            "    rng = random.Random(cfg.seed)\n\n"
            "    for epoch in range(1, max(1, cfg.epochs) + 1):\n"
            "        idxs = list(range(len(x_train)))\n"
            "        rng.shuffle(idxs)\n"
            "        batches = []\n"
            "        bs = max(1, cfg.batch_size)\n"
            "        for start in range(0, len(idxs), bs):\n"
            "            sel = idxs[start:start + bs]\n"
            "            batches.append((x_train[sel].to(device), y_train[sel].to(device)))\n"
            "        tr_loss = train_epoch(model, batches, optimizer, criterion)\n"
            "        val_loss, _ = validate_epoch(model, x_val.to(device), y_val.to(device), criterion)\n"
            "        history.append({'epoch': epoch, 'train_loss': round(tr_loss, 6), 'validation_loss': round(val_loss, 6)})\n"
            "        if val_loss <= best_val_loss:\n"
            "            best_val_loss = val_loss\n"
            "            best_epoch = epoch\n"
            "            torch.save({'epoch': epoch, 'state_dict': model.state_dict(), 'val_loss': val_loss, 'seed': cfg.seed}, best_ckpt)\n\n"
            "    saved = torch.load(best_ckpt, map_location=device, weights_only=True)\n"
            "    model.load_state_dict(saved['state_dict'])\n"
            "    final_val_loss, val_logits = validate_epoch(model, x_val.to(device), y_val.to(device), criterion)\n\n"
            "    pred_path = out_root / 'predictions.jsonl'\n"
            "    lines: list[str] = []\n"
            "    if task == 'regression':\n"
            "        preds_np = val_logits.squeeze(-1).numpy().tolist()\n"
            "        for row, pred_val in zip(labeled_val, preds_np):\n"
            "            rec = {\n"
            "                'sample_id': str(row['sample_id']),\n"
            "                'prediction': float(pred_val),\n"
            "                'ground_truth': float(row['label']),\n"
            "                'split_name': 'validation',\n"
            "            }\n"
            "            if row.get('group_id'):\n"
            "                rec['group_id'] = row['group_id']\n"
            "            lines.append(json.dumps(rec))\n"
            "    else:\n"
            "        probs = torch.softmax(val_logits, dim=-1).numpy()\n"
            "        pred_idxs = probs.argmax(axis=-1).tolist()\n"
            "        for row, p_idx, p_vec in zip(labeled_val, pred_idxs, probs.tolist()):\n"
            "            prob_map = {idx_to_label[i]: round(float(p), 6) for i, p in enumerate(p_vec)}\n"
            "            rec = {\n"
            "                'sample_id': str(row['sample_id']),\n"
            "                'prediction': idx_to_label[int(p_idx)],\n"
            "                'ground_truth': str(row['label']).strip(),\n"
            "                'probability_scores': prob_map,\n"
            "                'confidence': round(float(max(p_vec)), 6),\n"
            "                'split_name': 'validation',\n"
            "            }\n"
            "            if row.get('group_id'):\n"
            "                rec['group_id'] = row['group_id']\n"
            "                rec['speaker_id'] = row['group_id']\n"
            "            lines.append(json.dumps(rec))\n"
            "    pred_path.write_text('\\n'.join(lines) + '\\n', encoding='utf-8')\n\n"
            "    duration = round(time.monotonic() - started, 3)\n"
            "    ds_cfg = DatasetPipelineConfig()\n"
            "    summary = {\n"
            "        'status': 'succeeded',\n"
            "        'task_type': task,\n"
            "        'device': str(device),\n"
            "        'seed': cfg.seed,\n"
            "        'epochs_completed': len(history),\n"
            "        'best_epoch': best_epoch,\n"
            "        'best_validation_loss': round(best_val_loss, 6),\n"
            "        'final_validation_loss': round(final_val_loss, 6),\n"
            "        'parameter_count': int(total_params),\n"
            "        'train_samples': len(labeled_train),\n"
            "        'validation_samples': len(labeled_val),\n"
            "        'duration_seconds': duration,\n"
            "        'history': history,\n"
            "        'unresolved_hyperparameters': cfg.unresolved_hyperparameters,\n"
            "        'artifacts': ['checkpoints/best_model.pt', 'predictions.jsonl', 'training_summary.json', 'execution_manifest.json'],\n"
            "    }\n"
            "    summary_path = out_root / 'training_summary.json'\n"
            "    summary_path.write_text(json.dumps(summary, indent=2), encoding='utf-8')\n\n"
            "    manifest = {\n"
            "        'job_id': os.environ.get('TOPICDOC_JOB_ID'),\n"
            "        'framework': 'pytorch',\n"
            "        'model_class': ModelConfig().model_name,\n"
            "        'dataset_version_id': ds_cfg.dataset_version_id,\n"
            "        'dataset_split_id': ds_cfg.approved_split_id,\n"
            "        'seed': cfg.seed,\n"
            "        'epochs': len(history),\n"
            "        'batch_size': cfg.batch_size,\n"
            "        'learning_rate': cfg.learning_rate,\n"
            "        'loss_function': cfg.loss_function,\n"
            "        'optimizer': str(os.environ.get('TOPICDOC_OPTIMIZER') or (cfg.optimizer_config or {}).get('optimizer') or 'AdamW'),\n"
            "        'parameter_count': int(total_params),\n"
            "        'duration_seconds': duration,\n"
            "        'artifact_checksums': {\n"
            "            'checkpoints/best_model.pt': _sha256_file(best_ckpt),\n"
            "            'predictions.jsonl': _sha256_file(pred_path),\n"
            "            'training_summary.json': _sha256_file(summary_path),\n"
            "        },\n"
            "    }\n"
            "    (out_root / 'execution_manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')\n"
            "    return summary\n\n\n"
            "if __name__ == '__main__':\n"
            "    result = run_training()\n"
            "    print(json.dumps(result))\n"
        )
        return source, unresolved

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
        "def run_training(config: TrainingConfig | None = None, checkpoint_dir: str | None = None) -> dict[str, Any]:\n"
        '    """Coordinate seed handling, train/val loops, LR scheduling, and checkpoint interface (test holdout enforced)."""\n'
        "    cfg = config or TrainingConfig()\n"
        "    set_reproducibility_seed(cfg.seed)\n"
        "    # Explicit test holdout rule: do_not_use_test split inside run_training\n"
        "    loaders = build_dataloaders(batch_size=cfg.batch_size, allow_test_split=False)\n"
        f"    model = {class_name}(ModelConfig())\n"
        "    resolved_ckpt = Path(checkpoint_dir) if checkpoint_dir else (Path(os.environ.get('TOPICDOC_OUTPUT_DIR', 'outputs')) / 'checkpoints')\n"
        "    resolved_ckpt.mkdir(parents=True, exist_ok=True)\n"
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
