"""Static smoke-test file generator for generated model code projects (not executed in Phase 5)."""

from __future__ import annotations

import re
from typing import Any


def _safe_identifier(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", name.strip())
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"Model_{cleaned}"
    return cleaned


def generate_static_unit_tests(
    architecture_spec: dict[str, Any],
    *,
    framework: str,
) -> str:
    class_name = _safe_identifier(str(architecture_spec.get("model_name") or "ResearchModel"))
    return (
        '"""Auto-generated structural smoke tests for the research model project.\n\n'
        'Note: Run these inside an approved research execution environment (Phase 6+).\n'
        '"""\n\n'
        "import json\n"
        "from pathlib import Path\n\n\n"
        "def test_architecture_manifest_present():\n"
        "    arch_path = Path(__file__).resolve().parents[1] / 'architecture.json'\n"
        "    assert arch_path.is_file()\n"
        "    spec = json.loads(arch_path.read_text(encoding='utf-8'))\n"
        f"    assert spec['framework'].lower() == '{framework.lower()}'\n\n\n"
        "def test_model_module_exposes_class():\n"
        f"    from src.models.model import {class_name}, ModelConfig\n\n"
        "    cfg = ModelConfig()\n"
        "    assert cfg is not None\n"
        f"    assert {class_name} is not None\n"
    )
