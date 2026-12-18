"""Bounded non-destructive AI repair proposal generator requiring researcher approval."""

from __future__ import annotations

import ast
import json
from typing import Any

from execution.code_workspace.file_manager import normalize_relative_path
from execution.code_workspace.version_manager import WorkspaceVersionManager
from research_core.exceptions import AnalysisParsingError, ResearchInputValidationError
from research_core.providers.llm.base import LLMProvider
from research_core.services.code_validation.architecture_consistency import validate_code_project
from research_core.utils.json_parser import parse_json_response

MAX_REPAIR_FILES_PER_PROPOSAL = 5


def generate_repair_proposal(
    *,
    current_files: dict[str, str],
    validation_report: dict[str, Any],
    architecture_spec: dict[str, Any],
    framework: str,
    methodology: dict[str, Any] | None = None,
    dataset_split: dict[str, Any] | None = None,
    provider: LLMProvider | None = None,
) -> dict[str, Any]:
    """Generate a single bounded repair proposal without modifying existing workspace files."""
    errors = validation_report.get("errors") or []
    if not errors:
        return {
            "status": "no_repair_needed",
            "requires_researcher_approval": False,
            "changed_files": [],
            "explanations": {},
            "proposed_files": dict(current_files),
            "validation_report": validation_report,
        }

    proposed_files = dict(current_files)
    explanations: dict[str, str] = {}

    if provider is not None:
        prompt = (
            "You are proposing a minimal, surgical repair for static validation failures in a generated ML research project.\n"
            "Do NOT remove architecture components, execute code, or invent benchmark results.\n"
            f"ERRORS:\n{json.dumps(errors, ensure_ascii=False)}\n\n"
            "EXISTING FILES (excerpted):\n"
            + json.dumps({k: v[:3000] for k, v in current_files.items() if k.endswith(".py")}, ensure_ascii=False)
            + '\n\nReturn JSON object: {"edits": [{"file": "src/models/model.py", "explanation": "...", "content": "<full updated file>"}]}'
        )
        raw = provider.generate(prompt, temperature=0.1, response_mime_type="application/json")
        try:
            parsed = parse_json_response(raw.text)
            edits = parsed.get("edits") or []
            if not isinstance(edits, list) or not edits:
                raise AnalysisParsingError("Repair response contained no edits.")
            for edit in edits[:MAX_REPAIR_FILES_PER_PROPOSAL]:
                rel = normalize_relative_path(str(edit.get("file") or ""))
                new_content = str(edit.get("content") or "")
                if rel.endswith(".py"):
                    ast.parse(new_content, filename=rel)
                proposed_files[rel] = new_content
                explanations[rel] = str(edit.get("explanation") or "Applied validation repair.")
        except Exception as exc:  # noqa: BLE001
            raise ResearchInputValidationError(f"Bounded repair proposal failed validation: {exc}") from exc
    else:
        raise ResearchInputValidationError("LLMProvider is required to synthesize repair proposals.")

    diff_summary = WorkspaceVersionManager.compare_snapshots(current_files, proposed_files)
    revalidation = validate_code_project(
        proposed_files,
        architecture_spec=architecture_spec,
        framework=framework,
        methodology=methodology,
        dataset_split=dataset_split,
    )

    return {
        "status": "proposed_awaiting_researcher_approval",
        "requires_researcher_approval": True,
        "changed_files": [d["file"] for d in diff_summary["diffs"]],
        "diffs": diff_summary["diffs"],
        "explanations": explanations,
        "proposed_files": proposed_files,
        "validation_report": revalidation,
    }
