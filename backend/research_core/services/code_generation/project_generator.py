"""Complete editable source project layout builder."""

from __future__ import annotations

import json
from typing import Any

import yaml

from research_core.providers.llm.base import LLMProvider
from research_core.services.code_generation.dataset_code_generator import generate_dataset_pipeline_source
from research_core.services.code_generation.evaluation_code_generator import generate_evaluation_source
from research_core.services.code_generation.model_code_generator import generate_model_source
from research_core.services.code_generation.template_registry import FRAMEWORK_REQUIREMENTS
from research_core.services.code_generation.training_code_generator import generate_training_source
from research_core.services.code_validation.test_generator import generate_static_unit_tests


def assemble_code_project_files(
    *,
    architecture_spec: dict[str, Any],
    framework: str,
    methodology: dict[str, Any] | None,
    dataset_version: dict[str, Any] | None,
    dataset_split: dict[str, Any] | None,
    provider: LLMProvider | None = None,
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
        "tests/__init__.py": "",
        "tests/test_generated_model.py": test_src,
    }
    return {
        "files": files,
        "llm_metadata": llm_meta,
        "unresolved_hyperparameters": unresolved_hyper,
    }
