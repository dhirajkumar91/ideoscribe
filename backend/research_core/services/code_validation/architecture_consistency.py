"""Static AST & manifest consistency validation between ArchitectureSpecification and generated code."""

from __future__ import annotations

import ast
import re
from typing import Any

from research_core.services.code_validation.import_validator import inspect_imports_and_safety
from research_core.services.code_validation.syntax_validator import validate_python_syntax

_REQUIRED_PROJECT_FILES = (
    "architecture.json",
    "config.yaml",
    "requirements.txt",
    "README.md",
    "src/models/model.py",
    "src/data/pipeline.py",
    "src/training/trainer.py",
    "src/evaluation/evaluator.py",
    "tests/test_generated_model.py",
)

_WINDOWS_ABS_RE = re.compile(r"[A-Za-z]:\\")


def _safe_identifier(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", name.strip())
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"Model_{cleaned}"
    return cleaned


def _ast_symbols(source: str) -> tuple[set[str], set[str]]:
    classes: set[str] = set()
    functions: set[str] = set()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return classes, functions
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            classes.add(node.name)
        elif isinstance(node, ast.FunctionDef):
            functions.add(node.name)
    return classes, functions


def validate_code_project(
    files: dict[str, str],
    *,
    architecture_spec: dict[str, Any],
    framework: str,
    methodology: dict[str, Any] | None = None,
    dataset_split: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run static syntax, import, symbol, component-coverage, and split-policy validation without running code."""
    passed_checks: list[dict[str, str]] = []
    warnings: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    # 1. Required project structure
    missing_files = [path for path in _REQUIRED_PROJECT_FILES if path not in files]
    if missing_files:
        errors.append({
            "code": "missing_required_files",
            "detail": f"Project missing required file(s): {', '.join(missing_files)}.",
        })
    else:
        passed_checks.append({"check": "project_structure", "detail": "All required project files exist."})

    # 2. Syntax validation
    syntax = validate_python_syntax(files)
    if not syntax["valid"]:
        errors.extend(syntax["errors"])
    else:
        passed_checks.append({"check": "python_syntax", "detail": f"AST syntax valid across {len(syntax['checked_files'])} Python file(s)."})

    # 3. Imports & safety validation
    imports_report = inspect_imports_and_safety(files, framework=framework)
    warnings.extend(imports_report["warnings"])
    errors.extend(imports_report["errors"])
    if imports_report["valid"]:
        passed_checks.append({"check": "import_safety", "detail": "Static import and dynamic-execution safety checks passed."})

    # 4. Model class, forward/call entrypoint, and architecture component coverage
    model_src = files.get("src/models/model.py", "")
    expected_class = _safe_identifier(str(architecture_spec.get("model_name") or "ResearchModel"))
    classes, funcs = _ast_symbols(model_src)
    if expected_class not in classes:
        errors.append({
            "file": "src/models/model.py",
            "code": "missing_model_class",
            "detail": f"Expected model class '{expected_class}' was not found in src/models/model.py.",
        })
    expected_method = {"pytorch": "forward", "tensorflow": "call", "jax": "__call__"}.get(framework.lower(), "forward")
    if expected_method not in funcs:
        errors.append({
            "file": "src/models/model.py",
            "code": "missing_forward_method",
            "detail": f"Expected {framework} entrypoint method '{expected_method}' was not found.",
        })

    # Verify every architecture component_id or key is preserved cleanly in generated model code
    lowered_model = model_src.lower()
    missing_components: list[str] = []
    for comp in architecture_spec.get("components") or []:
        cid = str(comp.get("component_id") or "")
        if cid and cid.lower() not in lowered_model and str(comp.get("registry_key") or "").lower() not in lowered_model:
            missing_components.append(cid)
    if missing_components:
        errors.append({
            "file": "src/models/model.py",
            "code": "missing_architecture_components",
            "detail": f"Generated model code omits component(s): {', '.join(missing_components)}.",
        })
    elif model_src:
        passed_checks.append({"check": "architecture_consistency", "detail": "Model class, forward entrypoint, and all architecture components match specification."})

    # 5. Dataset pipeline: no hardcoded local host OS paths, and test holdout preserved
    data_src = files.get("src/data/pipeline.py", "")
    eval_src = files.get("src/evaluation/evaluator.py", "")
    train_src = files.get("src/training/trainer.py", "")
    for rel, content in (("src/data/pipeline.py", data_src), ("src/training/trainer.py", train_src)):
        if _WINDOWS_ABS_RE.search(content) or "/home/" in content or "/Users/" in content:
            errors.append({
                "file": rel,
                "code": "hardcoded_host_path",
                "detail": f"Hardcoded developer filesystem path detected in {rel}; use project-relative or storage URI references.",
            })

    if dataset_split:
        if "split_assignments" not in data_src and "train" not in data_src:
            warnings.append({
                "file": "src/data/pipeline.py",
                "code": "split_manifest_reference",
                "detail": "Dataset pipeline should explicitly reference split_assignments from the approved split manifest.",
            })

    if "test" in train_src.lower() and "holdout" not in train_src.lower() and "do_not_use_test" not in train_src.lower():
        warnings.append({
            "file": "src/training/trainer.py",
            "code": "training_test_split_guard",
            "detail": "Verify training loop uses only train and validation splits, never test split for model selection.",
        })

    if methodology and eval_src:
        for metric in methodology.get("evaluation_metrics") or []:
            if str(metric).lower() not in eval_src.lower():
                warnings.append({
                    "file": "src/evaluation/evaluator.py",
                    "code": "methodology_metric_missing_in_evaluator",
                    "detail": f"Methodology metric '{metric}' was not referenced in evaluator.py.",
                })

    # Flag explicitly uncertain static checks
    uncertain_checks = [
        "Dynamic runtime tensor shapes and framework backward-pass autograd behavior are not checked without sandboxed execution (Phase 6)."
    ]

    valid = len(errors) == 0
    status = "invalid" if not valid else ("valid_with_warnings" if warnings else "valid")
    return {
        "valid": valid,
        "status": status,
        "execution_verified": False,
        "passed_checks": passed_checks,
        "warnings": warnings,
        "errors": errors,
        "uncertain_checks": uncertain_checks,
        "syntax_report": syntax,
        "imports_report": imports_report,
    }
