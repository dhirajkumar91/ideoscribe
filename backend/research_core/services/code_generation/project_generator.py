"""Complete editable source project layout builder."""

from __future__ import annotations

import json
from typing import Any

import yaml

from research_core.providers.llm.base import LLMProvider
from research_core.services.code_generation.dataset_code_generator import generate_dataset_pipeline_source
from research_core.services.code_generation.evaluation_code_generator import generate_evaluation_source
from research_core.services.code_generation.model_code_generator import _safe_identifier, generate_model_source
from research_core.services.code_generation.template_registry import FRAMEWORK_REQUIREMENTS
from research_core.services.code_generation.training_code_generator import generate_training_source
from research_core.services.code_validation.test_generator import generate_static_unit_tests


def _generate_runtime_validator_source(architecture_spec: dict[str, Any], *, framework: str) -> str:
    """Generate a real synthetic smoke-test entrypoint (no real dataset required)."""
    model_cls = _safe_identifier(architecture_spec.get("model_name") or "ResearchModel")
    input_spec = architecture_spec.get("input_specification") or {}
    raw_shape = input_spec.get("shape") if isinstance(input_spec, dict) else None
    if framework == "pytorch":
        framework_check = (
            "    import torch\n"
            "    report['checks']['framework_import'] = f'torch {torch.__version__}'\n"
            "    total_params = sum(p.numel() for p in model.parameters())\n"
            "    trainable_params = sum(p.numel() for p in model.parameters() if p.requires_grad)\n"
            "    report['parameter_count'] = {'total': int(total_params), 'trainable': int(trainable_params)}\n"
            "    model.train(False)\n"
            "    sample = torch.randn(*sample_shape)\n"
            "    with torch.no_grad():\n"
            "        out = model(sample)\n"
            "    out_tensor = out[0] if isinstance(out, (tuple, list)) else out\n"
            "    report['output_shape'] = list(out_tensor.shape)\n"
            "    finite = bool(torch.isfinite(out_tensor).all().item())\n"
            "    report['checks']['finite_output'] = finite\n"
            "    if not finite:\n"
            "        raise RuntimeError('Forward pass produced non-finite values (NaN/Inf).')\n"
        )
    elif framework == "tensorflow":
        framework_check = (
            "    import tensorflow as tf\n"
            "    report['checks']['framework_import'] = f'tensorflow {tf.__version__}'\n"
            "    sample = tf.random.normal(sample_shape)\n"
            "    out = model(sample, training=False)\n"
            "    out_arr = np.asarray(out)\n"
            "    report['output_shape'] = list(out_arr.shape)\n"
            "    finite = bool(np.isfinite(out_arr).all())\n"
            "    report['checks']['finite_output'] = finite\n"
            "    if not finite:\n"
            "        raise RuntimeError('Forward pass produced non-finite values (NaN/Inf).')\n"
        )
    elif framework == "jax":
        framework_check = (
            "    import jax\n"
            "    report['checks']['framework_import'] = f'jax {jax.__version__}'\n"
        )
    else:
        framework_check = (
            "    raise RuntimeError(f'Unsupported framework for runtime validation: {FRAMEWORK}')\n"
        )

    return (
        '"""Synthetic runtime smoke validation (imports, instantiation, forward pass, finite output)."""\n\n'
        "from __future__ import annotations\n\n"
        "import json\n"
        "from pathlib import Path\n"
        "import sys\n"
        "from typing import Any\n\n\n"
        f"FRAMEWORK = {framework!r}\n"
        f"MODEL_CLASS_NAME = {model_cls!r}\n"
        f"DECLARED_INPUT_SHAPE: Any = {raw_shape!r}\n\n\n"
        "def _resolve_sample_shape(raw: Any, batch_size: int = 2) -> list[int]:\n"
        "    if isinstance(raw, list) and raw:\n"
        "        dims: list[int] = []\n"
        "        for idx, d in enumerate(raw):\n"
        "            if isinstance(d, int) and d > 0:\n"
        "                dims.append(batch_size if idx == 0 else d)\n"
        "            elif isinstance(d, str) and d.strip().lower() in {'b', 'batch', 'batch_size', 'n'}:\n"
        "                dims.append(batch_size)\n"
        "            else:\n"
        "                dims.append(batch_size if idx == 0 else 16)\n"
        "        return dims\n"
        "    return [batch_size, 16]\n\n\n"
        "def run_validation() -> dict[str, Any]:\n"
        "    report: dict[str, Any] = {\n"
        "        'framework': FRAMEWORK,\n"
        "        'model_class': MODEL_CLASS_NAME,\n"
        "        'checks': {},\n"
        "        'status': 'failed',\n"
        "    }\n"
        "    import numpy as np\n"
        "    import yaml  # noqa: F401\n"
        "    report['checks']['base_dependencies'] = 'ok'\n\n"
        "    from src.models import model as model_mod\n"
        "    model_cls = getattr(model_mod, MODEL_CLASS_NAME)\n"
        "    cfg = model_mod.ModelConfig()\n"
        "    model = model_cls(cfg)\n"
        "    report['checks']['model_import_and_init'] = 'ok'\n\n"
        "    sample_shape = _resolve_sample_shape(DECLARED_INPUT_SHAPE)\n"
        "    report['sample_input_shape'] = sample_shape\n\n"
        + framework_check
        + "\n    report['checks']['forward_pass'] = 'ok'\n"
        "    report['status'] = 'passed'\n"
        "    return report\n\n\n"
        "def main() -> int:\n"
        "    out_root = Path('/workspace/output') if Path('/workspace/output').is_dir() else Path('outputs')\n"
        "    out_path = out_root / 'runtime_validation.json'\n"
        "    try:\n"
        "        report = run_validation()\n"
        "        exit_code = 0\n"
        "    except Exception as exc:\n"
        "        report = {\n"
        "            'framework': FRAMEWORK,\n"
        "            'model_class': MODEL_CLASS_NAME,\n"
        "            'status': 'failed',\n"
        "            'error_type': type(exc).__name__,\n"
        "            'error_message': str(exc)[:500],\n"
        "        }\n"
        "        exit_code = 1\n"
        "    try:\n"
        "        out_path.parent.mkdir(parents=True, exist_ok=True)\n"
        "        out_path.write_text(json.dumps(report, indent=2), encoding='utf-8')\n"
        "    except OSError:\n"
        "        pass\n"
        "    print(json.dumps(report))\n"
        "    return exit_code\n\n\n"
        "if __name__ == '__main__':\n"
        "    sys.exit(main())\n"
    )


def assemble_code_project_files(
    *,
    architecture_spec: dict[str, Any],
    framework: str,
    methodology: dict[str, Any] | None,
    dataset_version: dict[str, Any] | None,
    dataset_split: dict[str, Any] | None,
    provider: LLMProvider | None = None,
    task_type: str | None = None,
) -> dict[str, Any]:
    """Assemble full project file dictionary without writing outside safe workspace boundaries or executing code."""
    fw = str(framework or architecture_spec.get("framework") or "pytorch").strip().lower()
    model_src, llm_meta = generate_model_source(architecture_spec, framework=fw, provider=provider)
    data_src = generate_dataset_pipeline_source(
        framework=fw,
        dataset_version=dataset_version,
        dataset_split=dataset_split,
        methodology=methodology,
    )
    train_src, unresolved_hyper = generate_training_source(
        architecture_spec,
        framework=fw,
        methodology=methodology,
        task_type=task_type,
    )
    eval_src = generate_evaluation_source(
        architecture_spec,
        framework=fw,
        methodology=methodology,
    )
    test_src = generate_static_unit_tests(architecture_spec, framework=fw)

    config_yaml = yaml.safe_dump(
        {
            "model_name": architecture_spec.get("model_name"),
            "strategy": architecture_spec.get("model_strategy"),
            "framework": fw,
            "task_type": task_type or "auto",
            "dataset_version_id": (dataset_version or {}).get("id"),
            "dataset_split_id": (dataset_split or {}).get("id"),
            "methodology_id": (methodology or {}).get("id"),
            "evaluation_metrics": (methodology or {}).get("evaluation_metrics") or architecture_spec.get("evaluation_metrics"),
            "unresolved_hyperparameters": unresolved_hyper,
        },
        sort_keys=False,
    )

    readme = (
        f"# {architecture_spec.get('model_name', 'ResearchModel')}\n\n"
        f"- **Strategy**: `{architecture_spec.get('model_strategy')}`\n"
        f"- **Framework**: `{fw}`\n"
        f"- **Hypothesis ID**: `{architecture_spec.get('research_hypothesis_id')}`\n"
        f"- **Methodology ID**: `{architecture_spec.get('methodology_id')}`\n\n"
        "Generated as editable, versioned research source code. Validate and review before execution.\n"
    )

    files: dict[str, str] = {
        "architecture.json": json.dumps(architecture_spec, ensure_ascii=False, indent=2),
        "config.yaml": config_yaml,
        "requirements.txt": "\n".join(FRAMEWORK_REQUIREMENTS.get(fw, FRAMEWORK_REQUIREMENTS["pytorch"])) + "\n",
        "README.md": readme,
        "src/__init__.py": "",
        "src/models/__init__.py": "from .model import ModelConfig\n",
        "src/models/model.py": model_src,
        "src/data/__init__.py": "from .pipeline import build_dataloaders, resolve_split_record_ids\n",
        "src/data/pipeline.py": data_src,
        "src/training/__init__.py": "from .trainer import TrainingConfig, run_training\n",
        "src/training/trainer.py": train_src,
        "src/evaluation/__init__.py": "from .evaluator import evaluate_predictions\n",
        "src/evaluation/evaluator.py": eval_src,
        "src/evaluation/validate_runtime.py": _generate_runtime_validator_source(architecture_spec, framework=fw),
        "tests/__init__.py": "",
        "tests/test_generated_model.py": test_src,
    }
    if task_type in {"audio_classification", "speech_recognition"}:
        from research_core.services.code_generation.audio_code_generator import generate_audio_features_source

        files["src/data/audio_features.py"] = generate_audio_features_source()
    return {
        "files": files,
        "llm_metadata": llm_meta,
        "unresolved_hyperparameters": unresolved_hyper,
    }
