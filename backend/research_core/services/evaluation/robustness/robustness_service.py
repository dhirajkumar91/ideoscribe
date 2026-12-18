"""Controlled robustness evaluation engine (preserves original dataset and label semantics)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from adapters.storage.local_stores import LocalExperimentArtifactStore
from research_core.config import PlatformSettings
from research_core.domains.builtin import create_default_domain_registry
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.services.evaluation.metrics.registry import MetricRegistry, create_default_metric_registry
from research_core.services.evaluation.prediction_contract import (
    iter_prediction_chunks,
    load_and_verify_prediction_bytes,
)
from research_core.services.evaluation.schemas import RobustnessEvaluationInput
from research_core.storage.base import ExperimentArtifactStore


class RobustnessEvaluationService:
    def __init__(
        self,
        repository: Any,
        *,
        metric_registry: MetricRegistry | None = None,
        artifact_store: ExperimentArtifactStore | None = None,
    ) -> None:
        self._repo = repository
        self._registry = metric_registry or create_default_metric_registry()
        self._artifact_store = artifact_store
        self._domains = create_default_domain_registry()

    def _store(self) -> ExperimentArtifactStore:
        if self._artifact_store is not None:
            return self._artifact_store
        return LocalExperimentArtifactStore(PlatformSettings.from_env().storage.experiment_artifacts_dir)

    def evaluate_robustness(
        self,
        *,
        owner_id: str,
        run_id: str,
        payload: RobustnessEvaluationInput,
    ) -> dict[str, Any]:
        run = self._repo.get_run(owner_id, run_id)
        if run is None:
            raise AnalysisNotFoundError(f"Experiment run '{run_id}' not found.")
        base_eval = self._repo.get_evaluation(owner_id, payload.evaluation_id)
        if base_eval is None or base_eval["run_id"] != run["id"]:
            raise ResearchInputValidationError("Baseline evaluation must belong to the target run.")

        domain = self._domains.get(payload.domain_id) or self._domains.require("general")
        allowed_transforms = {t["id"]: t for t in domain.robustness_transformations()}
        # Also allow universal base transforms (missing_data_mask, gaussian_noise, subgroup_shift)
        for base_t in self._domains.require("general").robustness_transformations():
            allowed_transforms.setdefault(base_t["id"], base_t)

        t_meta = allowed_transforms.get(payload.transformation_id)
        if t_meta is None:
            raise ResearchInputValidationError(
                f"Transformation '{payload.transformation_id}' is not registered for domain '{domain.domain_id}'."
            )
        if not t_meta.get("preserves_labels", True):
            raise ResearchInputValidationError("Transformations that alter label semantics are forbidden in evaluation robustness tests.")

        perturbed_art_id = payload.perturbed_predictions_artifact_id
        if not perturbed_art_id:
            raise ResearchInputValidationError(
                "perturbed_predictions_artifact_id pointing to sandbox-evaluated predictions under the transformed data is required; never fabricating robustness scores."
            )
        pert_art = self._repo.get_artifact(owner_id, perturbed_art_id)
        if pert_art is None or pert_art.get("job_id") is None:
            raise AnalysisNotFoundError("Perturbed predictions artifact not found or inaccessible.")

        raw_pert = load_and_verify_prediction_bytes(
            artifact=pert_art,
            owner_id=owner_id,
            project_id=run["project_id"],
            artifact_store=self._store(),
        )
        pert_records = []
        for chunk in iter_prediction_chunks(raw_pert, expected_split_name=base_eval["split_name"]):
            pert_records.extend(chunk)

        base_metrics = {
            m["metric_name"]: m["metric_value"]
            for m in (base_eval.get("metrics") or [])
            if m["metric_name"] != "execution_duration_seconds" and self._registry.has(m["metric_name"])
        }
        computed_pert = self._registry.compute_selected(list(base_metrics.keys()), pert_records)
        perturbed_metrics = {m.name: m.value for m in computed_pert}
        deltas = {
            k: round(perturbed_metrics[k] - base_metrics[k], 6)
            for k in base_metrics
        }

        spec_hash = hashlib.sha256(
            json.dumps(
                {
                    "transformation_id": payload.transformation_id,
                    "parameters": payload.transformation_parameters,
                    "severity_level": payload.severity_level,
                    "seed": payload.random_seed,
                    "source_dataset_version_id": run["dataset_version_id"],
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()

        return self._repo.create_robustness_evaluation({
            "owner_id": owner_id,
            "project_id": run["project_id"],
            "experiment_id": run["experiment_id"],
            "run_id": run["id"],
            "baseline_evaluation_id": base_eval["id"],
            "original_dataset_version_id": run["dataset_version_id"],
            "domain_id": domain.domain_id,
            "transformation_id": payload.transformation_id,
            "transformation_parameters": dict(payload.transformation_parameters),
            "transformation_sha256": spec_hash,
            "severity_level": payload.severity_level,
            "random_seed": payload.random_seed,
            "perturbed_predictions_artifact_id": pert_art["id"],
            "baseline_metrics": base_metrics,
            "perturbed_metrics": perturbed_metrics,
            "degradation_deltas": deltas,
            "original_dataset_mutated": False,
            "notes": payload.notes,
        })

    def list_by_evaluation(self, owner_id: str, evaluation_id: str) -> list[dict[str, Any]]:
        ev = self._repo.get_evaluation(owner_id, evaluation_id)
        if ev is None:
            raise AnalysisNotFoundError(f"Evaluation '{evaluation_id}' not found.")
        return self._repo.list_robustness_for_evaluation(owner_id, ev["id"])
