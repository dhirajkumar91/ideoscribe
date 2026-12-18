"""Baseline comparison engine across internal evaluations and external published benchmarks."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import AnalysisNotFoundError
from research_core.services.evaluation.schemas import EvaluationCompareInput


class BaselineComparisonService:
    def __init__(self, repository: Any) -> None:
        self._repo = repository

    def compare(self, owner_id: str, payload: EvaluationCompareInput) -> dict[str, Any]:
        evals: list[dict[str, Any]] = []
        for eid in payload.evaluation_ids:
            ev = self._repo.get_evaluation(owner_id, eid)
            if ev is None:
                raise AnalysisNotFoundError(f"Evaluation '{eid}' not found.")
            evals.append(ev)

        dataset_versions = {e["dataset_version_id"] for e in evals}
        splits = {e["dataset_split_id"] for e in evals}
        split_names = {e["split_name"] for e in evals}
        task_types = {e["task_type"] for e in evals}
        sample_counts = {e["sample_count"] for e in evals}

        warnings: list[str] = []
        if len(dataset_versions) > 1:
            warnings.append("Evaluations span different dataset_version_ids; metrics are not directly comparable.")
        if len(splits) > 1 or len(split_names) > 1:
            warnings.append("Evaluations span different dataset splits; cross-split comparisons are incompatible.")
        if len(task_types) > 1:
            warnings.append("Evaluations evaluate different task types.")
        if len(sample_counts) > 1:
            warnings.append(f"Sample counts differ across evaluations: {sorted(sample_counts)}.")

        if payload.published_baselines:
            warnings.append(
                "External published baselines are external literature figures and may differ in preprocessing, splits, or hardware unless independently verified on the exact same protocol."
            )

        targets: list[dict[str, Any]] = []
        metric_definitions: dict[str, set[str]] = {}
        all_metric_names: set[str] = set()

        for ev in evals:
            m_map: dict[str, Any] = {}
            for m in ev.get("metrics") or []:
                m_map[m["metric_name"]] = {
                    "value": m["metric_value"],
                    "unit": m.get("unit") or "",
                    "definition_version": m.get("definition_version") or "",
                    "higher_is_better": m.get("higher_is_better", True),
                }
                all_metric_names.add(m["metric_name"])
                metric_definitions.setdefault(m["metric_name"], set()).add(m.get("definition_version") or "")
            targets.append({
                "kind": "project_evaluation",
                "target_id": ev["id"],
                "label": f"Eval {ev['id'][:8]} ({ev['split_name']})",
                "experiment_id": ev["experiment_id"],
                "run_id": ev["run_id"],
                "dataset_version_id": ev["dataset_version_id"],
                "dataset_split_id": ev["dataset_split_id"],
                "split_name": ev["split_name"],
                "sample_count": ev["sample_count"],
                "reproducibility_fingerprint": ev.get("reproducibility_fingerprint") or "",
                "metrics": m_map,
            })

        for idx, pub in enumerate(payload.published_baselines):
            m_map = {}
            for m_name, m_val in pub.metrics.items():
                key = m_name.strip().lower()
                all_metric_names.add(key)
                m_map[key] = {
                    "value": float(m_val),
                    "unit": "",
                    "definition_version": "external_published",
                    "verified_by_researcher": pub.verified_by_researcher,
                }
            targets.append({
                "kind": "published_baseline",
                "target_id": f"published_{idx + 1}",
                "label": pub.label,
                "source_paper_id": pub.source_paper_id,
                "doi": pub.doi,
                "dataset_name": pub.dataset_name,
                "split_name": pub.split_name,
                "evaluation_protocol": pub.evaluation_protocol,
                "citation_metadata": pub.citation_metadata,
                "verified_by_researcher": pub.verified_by_researcher,
                "metrics": m_map,
            })

        for m_name, defs in metric_definitions.items():
            if len(defs) > 1:
                warnings.append(f"Metric '{m_name}' uses differing definition versions: {sorted(defs)}.")

        matrix = []
        for m_name in sorted(all_metric_names):
            matrix.append({
                "metric_name": m_name,
                "values_by_target": {
                    t["target_id"]: t["metrics"].get(m_name)
                    for t in targets
                },
            })

        return {
            "comparable_conditions": len(warnings) == 0,
            "compatibility_warnings": warnings,
            "targets": targets,
            "metric_matrix": matrix,
            "note": "Descriptive baseline comparison only; verify significance via Statistical Analysis on sample-level scores.",
        }
