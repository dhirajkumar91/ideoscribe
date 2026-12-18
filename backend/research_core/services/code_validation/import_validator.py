"""AST-based static import inspection and unsafe-execution call screening."""

from __future__ import annotations

import ast
import sys
from typing import Any

_STDLIB_NAMES = getattr(sys, "stdlib_module_names", frozenset({
    "abc", "argparse", "csv", "dataclasses", "datetime", "hashlib", "json", "logging",
    "math", "os", "pathlib", "random", "statistics", "sys", "typing", "unittest",
}))

_FRAMEWORK_MODULES = {
    "pytorch": {"torch", "torchvision", "torchaudio"},
    "tensorflow": {"tensorflow", "tf_keras", "keras"},
    "jax": {"jax", "flax", "optax", "haiku"},
}

_COMMON_SCIENTIFIC = {"numpy", "pandas", "scipy", "yaml", "pytest", "pydantic", "src"}
_FORBIDDEN_MODULES = {"subprocess", "ctypes", "pty", "socket", "http", "urllib", "requests", "shutil"}
_FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "system", "popen"}


def inspect_imports_and_safety(files: dict[str, str], *, framework: str) -> dict[str, Any]:
    warnings: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    discovered_imports: dict[str, list[str]] = {}

    allowed_roots = set(_STDLIB_NAMES) | set(_COMMON_SCIENTIFIC) | _FRAMEWORK_MODULES.get(framework.lower(), set())

    for rel_path, source in sorted(files.items()):
        if not rel_path.endswith(".py"):
            continue
        try:
            tree = ast.parse(source, filename=rel_path)
        except SyntaxError:
            continue

        file_imports: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    file_imports.append(alias.name)
                    if top in _FORBIDDEN_MODULES:
                        errors.append({
                            "file": rel_path,
                            "code": "forbidden_import",
                            "detail": f"Generated research code must not import '{alias.name}'.",
                        })
                    elif top not in allowed_roots and not rel_path.startswith("tests/"):
                        warnings.append({
                            "file": rel_path,
                            "code": "unverified_dependency_import",
                            "detail": f"Import '{alias.name}' is outside standard {framework}/scientific modules.",
                        })
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                top = node.module.split(".")[0]
                file_imports.append(node.module)
                if top in _FORBIDDEN_MODULES:
                    errors.append({
                        "file": rel_path,
                        "code": "forbidden_import",
                        "detail": f"Generated research code must not import from '{node.module}'.",
                    })
                elif top not in allowed_roots and not rel_path.startswith("tests/"):
                    warnings.append({
                        "file": rel_path,
                        "code": "unverified_dependency_import",
                        "detail": f"Import '{node.module}' is outside standard {framework}/scientific modules.",
                    })
            elif isinstance(node, ast.Call):
                call_name = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
                )
                if call_name in _FORBIDDEN_CALLS:
                    errors.append({
                        "file": rel_path,
                        "code": "forbidden_dynamic_execution",
                        "detail": f"Call to '{call_name}()' is prohibited in generated research code.",
                    })

        discovered_imports[rel_path] = sorted(set(file_imports))

    return {
        "valid": len(errors) == 0,
        "imports": discovered_imports,
        "warnings": warnings,
        "errors": errors,
    }
