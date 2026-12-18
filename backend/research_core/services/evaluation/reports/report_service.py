"""Structured evaluation report assembly and artifact export (JSON / Markdown / HTML)."""

from __future__ import annotations

import html
import json
from typing import Any

from adapters.storage.local_stores import LocalExperimentArtifactStore
from research_core.config import PlatformSettings
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.storage.base import ExperimentArtifactStore


def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Evaluation Report — {report['evaluation_id']}",
        "",
        f"- **Experiment ID**: `{report['experiment_id']}`",
        f"- **Run ID**: `{report['run_id']}`",
        f"- **Dataset Split**: `{report['split_name']}` (Final Test Evaluation: `{report['is_final_test_evaluation']}`)",
        f"- **Sample Count**: {report['sample_count']}",
        f"- **Reproducibility Fingerprint**: `{report.get('reproducibility_fingerprint') or 'unavailable'}`",
        "",
        "## Measured Metrics",
        "",
        "| Metric | Value | Unit | Definition Version |",
        "| --- | --- | --- | --- |",
    ]
    for m in report.get("metrics") or []:
        lines.append(f"| {m['metric_name']} | {m['metric_value']} | {m.get('unit') or ''} | {m.get('definition_version') or ''} |")

    if report.get("statistical_analyses"):
        lines.extend(["", "## Statistical Analyses", ""])
        for st in report["statistical_analyses"]:
            lines.append(
                f"- `{st['metric_name']}` ({st['test_method']}): p={st.get('adjusted_p_value') or st.get('p_value')}, significant={st['statistically_significant']}, d={st.get('effect_size', {}).get('cohens_d')}"
            )

    if report.get("warnings"):
        lines.extend(["", "## Warnings", ""])
        for w in report["warnings"]:
            lines.append(f"- {w}")

    lines.extend(["", "## Limitations", ""])
    for lim in report.get("limitations") or []:
        lines.append(f"- {lim}")
    return "\n".join(lines) + "\n"


class EvaluationReportService:
    def __init__(self, repository: Any, *, artifact_store: ExperimentArtifactStore | None = None) -> None:
        self._repo = repository
        self._artifact_store = artifact_store

    def _store(self) -> ExperimentArtifactStore:
        if self._artifact_store is not None:
            return self._artifact_store
        return LocalExperimentArtifactStore(PlatformSettings.from_env().storage.experiment_artifacts_dir)

    def build_and_save_report(self, owner_id: str, evaluation_id: str) -> dict[str, Any]:
        ev = self._repo.get_evaluation(owner_id, evaluation_id)
        if ev is None:
            raise AnalysisNotFoundError(f"Evaluation '{evaluation_id}' not found.")

        stats = self._repo.list_statistical_reports_for_eval(owner_id, ev["id"])
        errors = self._repo.list_error_reports_for_eval(owner_id, ev["id"])
        robustness = self._repo.list_robustness_for_evaluation(owner_id, ev["id"])
        proposals = self._repo.list_proposals_for_evaluation(owner_id, ev["id"])

        warnings: list[str] = []
        if ev["is_final_test_evaluation"]:
            warnings.append("Final held-out test split evaluation: results must not be used for iterative hyperparameter selection.")
        if not stats:
            warnings.append("No formal statistical significance test has been executed for this evaluation yet.")

        limitations = [
            "Every reported figure traces strictly to recorded evaluation measurements and verified prediction artifacts.",
            "Observed metric differences do not prove causal mechanism without controlled ablation and paired significance evidence.",
        ]

        report_body = {
            "evaluation_id": ev["id"],
            "experiment_id": ev["experiment_id"],
            "run_id": ev["run_id"],
            "architecture_version_id": ev["architecture_version_id"],
            "code_generation_version_id": ev["code_generation_version_id"],
            "dataset_version_id": ev["dataset_version_id"],
            "dataset_split_id": ev["dataset_split_id"],
            "split_name": ev["split_name"],
            "is_final_test_evaluation": ev["is_final_test_evaluation"],
            "evaluation_protocol": ev["evaluation_protocol"],
            "sample_count": ev["sample_count"],
            "metrics": ev["metrics"],
            "statistical_analyses": stats,
            "error_analysis_refs": [e["id"] for e in errors],
            "robustness_evaluation_refs": [r["id"] for r in robustness],
            "optimization_proposal_refs": [p["id"] for p in proposals],
            "reproducibility_fingerprint": ev.get("reproducibility_fingerprint") or "",
            "warnings": warnings,
            "limitations": limitations,
        }

        return self._repo.upsert_evaluation_report({
            "owner_id": owner_id,
            "project_id": ev["project_id"],
            "evaluation_id": ev["id"],
            "experiment_id": ev["experiment_id"],
            "run_id": ev["run_id"],
            "report_json": report_body,
            "warnings": warnings,
            "limitations": limitations,
        })

    def export_report(self, owner_id: str, evaluation_id: str, *, export_format: str = "json") -> dict[str, Any]:
        fmt = export_format.strip().lower()
        if fmt not in {"json", "markdown", "html"}:
            raise ResearchInputValidationError("Supported report export formats are 'json', 'markdown', and 'html'.")
        saved = self.build_and_save_report(owner_id, evaluation_id)
        body = saved["report_json"]
        if fmt == "json":
            content = json.dumps(body, indent=2, sort_keys=True).encode("utf-8")
            fname = "evaluation_report.json"
            ctype = "application/json"
        elif fmt == "markdown":
            content = _render_markdown(body).encode("utf-8")
            fname = "evaluation_report.md"
            ctype = "text/markdown"
        else:
            md_escaped = html.escape(_render_markdown(body))
            content = f"<!doctype html><html><body><pre>{md_escaped}</pre></body></html>".encode("utf-8")
            fname = "evaluation_report.html"
            ctype = "text/html"

        ref = self._store().store_artifact(
            owner_id=owner_id,
            project_id=saved["project_id"],
            experiment_id=f"eval_report_{evaluation_id}",
            filename=fname,
            content=content,
            content_type=ctype,
        )
        return {
            "report_id": saved["id"],
            "evaluation_id": evaluation_id,
            "format": fmt,
            "sha256": ref.sha256,
            "size_bytes": ref.size_bytes,
            "storage_uri": ref.storage_uri,
            "content_text": content.decode("utf-8"),
        }
