"""Ablation Study Engine grouping controlled architectural variant runs and flagging confounders."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.services.evaluation.ablation.ablation_comparator import detect_ablation_confounders
from research_core.services.evaluation.schemas import AblationStudyCreateInput


def _extract_metric(eval_row: dict[str, Any] | None, metric_name: str) -> float | None:
    if not eval_row:
        return None
    target = metric_name.strip().lower()
    for m in eval_row.get("metrics") or []:
        if str(m.get("metric_name") or "").strip().lower() == target:
            return float(m["metric_value"])
    return None


class AblationAnalysisService:
    def __init__(self, repository: Any) -> None:
        self._repo = repository

    def create_study(
        self,
        *,
        owner_id: str,
        experiment_id: str,
        payload: AblationStudyCreateInput,
    ) -> dict[str, Any]:
        base_exp = self._repo.get_experiment(owner_id, experiment_id)
        if base_exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")

        base_run = self._repo.get_run(owner_id, payload.baseline_run_id)
        if base_run is None or base_run["experiment_id"] != base_exp["id"]:
            raise ResearchInputValidationError("Baseline run must exist inside the target experiment.")
        if base_run.get("status") != "succeeded":
            raise ResearchInputValidationError("Baseline run must have status 'succeeded' before ablation analysis.")

        base_cfg_ver = self._repo.get_config_version(owner_id, base_exp["id"], base_run["config_version_id"])
        base_cfg = (base_cfg_ver or {}).get("configuration_json") or {}

        base_eval = (
            self._repo.get_evaluation(owner_id, payload.baseline_evaluation_id)
            if payload.baseline_evaluation_id
            else (self._repo.list_evaluations_for_run(owner_id, base_run["id"])[:1] or [None])[0]
        )
        base_metric_val = _extract_metric(base_eval, payload.target_metric)

        variant_rows: list[dict[str, Any]] = []
        any_confounded = False

        for var in payload.variants:
            if not var.removed_components and not var.modified_components:
                raise ResearchInputValidationError(
                    f"Ablation variant '{var.variant_name}' must declare removed_components or modified_components."
                )
            var_run = self._repo.get_run(owner_id, var.run_id)
            if var_run is None or var_run["experiment_id"] != var.experiment_id or var_run["project_id"] != base_exp["project_id"]:
                raise ResearchInputValidationError(f"Ablation variant '{var.variant_name}' run is missing or outside this project.")
            if var_run.get("status") != "succeeded":
                raise ResearchInputValidationError(f"Ablation variant '{var.variant_name}' run must be 'succeeded'.")

            var_cfg_ver = self._repo.get_config_version(owner_id, var.experiment_id, var_run["config_version_id"])
            var_cfg = (var_cfg_ver or {}).get("configuration_json") or {}

            confounders = detect_ablation_confounders(
                baseline_cfg=base_cfg,
                variant_cfg=var_cfg,
                baseline_dataset_version_id=base_run["dataset_version_id"],
                variant_dataset_version_id=var_run["dataset_version_id"],
                baseline_split_id=base_run["dataset_split_id"],
                variant_split_id=var_run["dataset_split_id"],
            )
            if confounders:
                any_confounded = True

            var_eval = (
                self._repo.get_evaluation(owner_id, var.evaluation_id)
                if var.evaluation_id
                else (self._repo.list_evaluations_for_run(owner_id, var_run["id"])[:1] or [None])[0]
            )
            var_metric_val = _extract_metric(var_eval, payload.target_metric)
            delta = (var_metric_val - base_metric_val) if (var_metric_val is not None and base_metric_val is not None) else None

            variant_rows.append({
                "variant_name": var.variant_name,
                "experiment_id": var.experiment_id,
                "run_id": var_run["id"],
                "evaluation_id": var_eval["id"] if var_eval else None,
                "architecture_version_id": var.architecture_version_id,
                "removed_components": list(var.removed_components),
                "modified_components": list(var.modified_components),
                "target_metric_value": var_metric_val,
                "delta_vs_baseline": delta,
                "controlled_comparison": len(confounders) == 0,
                "confounders": confounders,
            })

        return self._repo.create_ablation_study(
            study_data={
                "owner_id": owner_id,
                "project_id": base_exp["project_id"],
                "experiment_id": base_exp["id"],
                "name": payload.name,
                "description": payload.description,
                "baseline_run_id": base_run["id"],
                "baseline_architecture_version_id": base_run["architecture_version_id"],
                "baseline_evaluation_id": base_eval["id"] if base_eval else None,
                "target_metric": payload.target_metric.strip().lower(),
                "baseline_metric_value": base_metric_val,
                "controlled_conditions": not any_confounded,
                "warnings": (
                    ["Confounding parameter or dataset differences detected across one or more ablation variants; interpret component attribution cautiously."]
                    if any_confounded
                    else []
                ),
            },
            variants=variant_rows,
        )

    def list_studies(self, owner_id: str, experiment_id: str) -> list[dict[str, Any]]:
        exp = self._repo.get_experiment(owner_id, experiment_id)
        if exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")
        return self._repo.list_ablation_studies(owner_id, exp["id"])

    def get_study(self, owner_id: str, study_id: str) -> dict[str, Any]:
        row = self._repo.get_ablation_study(owner_id, study_id)
        if row is None:
            raise AnalysisNotFoundError(f"Ablation study '{study_id}' not found.")
        return row
