"""AST-only Python syntax validation (never executes generated source code)."""

from __future__ import annotations

import ast
from typing import Any


def validate_python_syntax(files: dict[str, str]) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    checked_files: list[str] = []

    for rel_path, source in sorted(files.items()):
        if not rel_path.endswith(".py"):
            continue
        checked_files.append(rel_path)
        try:
            ast.parse(source, filename=rel_path)
        except SyntaxError as exc:
            errors.append({
                "file": rel_path,
                "line": exc.lineno,
                "offset": exc.offset,
                "code": "python_syntax_error",
                "detail": str(exc.msg),
            })

    return {
        "valid": len(errors) == 0,
        "checked_files": checked_files,
        "errors": errors,
    }
