"""The generated trainer runs as a script and uses the run settings chosen in the app."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from research_core.services.code_generation.project_generator import assemble_code_project_files

pytest.importorskip("torch")


ARCH = {
    "model_name": "TinyNet",
    "framework": "pytorch",
    "input_specification": {"shape": ["batch", 16]},
    "components": [
        {"component_id": "head", "category": "classification_head", "registry_key": "classification_head",
         "config": {"in_features": 16, "num_classes": 2}},
    ],
}


def test_full_run_trainer_uses_chosen_epochs_and_batch_size(tmp_path: Path) -> None:
    files = assemble_code_project_files(
        architecture_spec=ARCH,
        framework="pytorch",
        methodology={"hyperparameters": {"epochs": 10, "learning_rate": 0.01}},
        dataset_version=None,
        dataset_split=None,
    )["files"]
    code_dir = tmp_path / "code"
    for rel, content in files.items():
        target = code_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    output_dir = tmp_path / "output"

    # Same command, working directory and variables as the sandbox worker.
    env = {
        **os.environ,
        "PYTHONPATH": str(code_dir),
        "TOPICDOC_EPOCH_LIMIT": "3",
        "TOPICDOC_BATCH_SIZE": "8",
        "TOPICDOC_SEED": "7",
        "TOPICDOC_OUTPUT_DIR": str(output_dir),
    }
    result = subprocess.run(
        [sys.executable, str(code_dir / "src" / "training" / "trainer.py")],
        cwd=code_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr

    summary = json.loads((output_dir / "training_summary.json").read_text(encoding="utf-8"))
    assert summary["epochs_configured"] == 3
    assert summary["measured_metrics"] is None
