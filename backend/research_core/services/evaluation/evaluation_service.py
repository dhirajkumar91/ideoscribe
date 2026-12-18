"""Core Phase 8 EvaluationService executing validated chunked prediction evaluation & persistence."""

from __future__ import annotations

import math
from typing import Any
from uuid import uuid4

from adapters.storage.local_stores import LocalExperimentArtifactStore
from execution.jobs.job_manager import ExecutionJobManager
from research_core.config import PlatformSettings
from research_core.domains.builtin import create_default_domain_registry
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.schemas.execution import ExecutionRequestConfig
from research_core.services.evaluation.evaluation_validator import validate_evaluation_prerequisites
from research_core.services.evaluation.metrics.registry import MetricRegistry, create_default_metric_registry
from research_core.services.evaluation.prediction_contract import (
    iter_prediction_chunks,
    load_and_verify_prediction_bytes,
)
from research_core.services.evaluation.schemas import EvaluationCreateInput
from research_core.storage.base import ExperimentArtifactStore


class EvaluationService:
    def __init__(
        self,
        repository: Any,
        *,
        metric_registry: MetricRegistry | None = None,
        artifact_store: ExperimentArtifactStore | None = None,
        execution_manager: ExecutionJobManager | None = None,
    ) -> None:
        self._repo = repository
        self._registry = metric_registry or create_default_metric_registry()
        self._artifact_store = artifact_store
        self._exec_manager = execution_manager
        self._domains = create_default_domain_registry()

    def _store(self) -> ExperimentArtifactStore:
        if self._artifact_store is not None:
            return self._artifact_store
        return LocalExperimentArtifactStore(PlatformSettings.from_env().storage.experiment_artifacts_dir)

    def evaluate_run(
        self,
        *,
        owner_id: str,
        run_id: str,
        payload: EvaluationCreateInput,
    ) -> dict[str, Any]:
        # Never run arbitrary user-supplied custom metric code in FastAPI; queue via sandbox if requested.
        if payload.custom_metric_code_project_id:
            if not payload.approved_for_execution:
                raise ResearchInputValidationError(
                    "Sandbox execution for custom evaluation metrics requires approved_for_execution=True."
                )
            if self._exec_manager is None or not payload.custom_metric_environment_id:
                raise ResearchInputValidationError(
                    "Custom evaluation code must be submitted through ExecutionJobManager with a validated environment_id."
                )
            run = self._repo.get_run(owner_id, run_id)
            if run is None:
                raise AnalysisNotFoundError(f"Experiment run '{run_id}' not found.")
            req = ExecutionRequestConfig(
                environment_id=payload.custom_metric_environment_id,
                dataset_version_id=run["dataset_version_id"],
                dataset_split_id=run["dataset_split_id"],
                entry_point="src/evaluation/evaluate.py",
            )
            sandbox_job = self._exec_manager.submit_job(
                owner_id=owner_id,
                code_project_id=payload.custom_metric_code_project_id,
                request=req,
            )
            return {
                "status": "queued_sandbox_evaluation",
                "execution_job_id": sandbox_job["id"],
                "run_id": run_id,
            }

        ctx = validate_evaluation_prerequisites(
            repo=self._repo,
            owner_id=owner_id,
            run_id=run_id,
            payload=payload,
            metric_registry=self._registry,
        )
        run = ctx["run"]
        exp = ctx["experiment"]
        split = ctx["dataset_split"]
        pred_art = ctx["prediction_artifact"]
        store = self._store()

        raw_bytes = load_and_verify_prediction_bytes(
            artifact=pred_art,
            owner_id=owner_id,
            project_id=exp["project_id"],
            artifact_store=store,
        )

        # Enforce dataset split membership if recorded in split_assignments
        assignments = split.get("split_assignments") or {}
        authorized_ids: set[str] | None = None
        split_key = payload.split_name.strip().lower()
        split_list = assignments.get(split_key)
        if isinstance(split_list, list) and split_list and all(isinstance(x, str) for x in split_list):
            authorized_ids = set(split_list)

        records = []
        for chunk in iter_prediction_chunks(
            raw_bytes,
            expected_split_name=payload.split_name,
            authorized_sample_ids=authorized_ids,
        ):
            records.extend(chunk)

        eval_cfg = {"positive_label": payload.positive_label, **(payload.evaluation_protocol or {})}
        computed = self._registry.compute_selected(ctx["selected_metrics"], records, config=eval_cfg)

        domain_plugin = self._domains.get(payload.domain_id)
        protocol_meta = domain_plugin.evaluation_protocol() if domain_plugin else {"domain_id": payload.domain_id}

        # Persist per-sample metric summary outside PostgreSQL in ArtifactStore when present
        eval_id = str(uuid4())
        per_sample_payload = {
            "evaluation_id": eval_id,
            "run_id": run["id"],
            "split_name": split_key,
            "sample_ids": [r.sample_id for r in records],
            "per_sample_scores": {m.name: m.per_sample_scores for m in computed if m.per_sample_scores is not None},
            "predictions": [
                {"sample_id": r.sample_id, "correct": bool(r.prediction == r.ground_truth), "group_id": r.group_id or r.speaker_id}
                for r in records
            ],
        }
        import json as _json

        summary_ref = store.store_artifact(
            owner_id=owner_id,
            project_id=exp["project_id"],
            experiment_id=f"eval_{eval_id}",
            filename="per_sample_scores.json",
            content=_json.dumps(per_sample_payload, separators=(",", ":")).encode("utf-8"),
            content_type="application/json",
        )

        # Merge runtime performance metadata from ExecutionJob when recorded
        job = ctx["job"]
        perf_metrics: list[dict[str, Any]] = []
        if job.get("duration_seconds") is not None:
            perf_metrics.append({
                "metric_name": "execution_duration_seconds",
                "metric_value": float(job["duration_seconds"]),
                "unit": "seconds",
                "definition_version": "perf.duration.v1",
                "aggregation_method": "job_wall_clock",
                "higher_is_better": False,
                "sample_count": len(records),
                "details": {},
            })

        metric_rows = [
            {
                "metric_name": m.name,
                "metric_value": float(m.value) if math.isfinite(float(m.value)) else 0.0,
                "unit": m.unit,
                "definition_version": m.definition_version,
                "aggregation_method": m.aggregation_method,
                "higher_is_better": m.higher_is_better,
                "sample_count": m.sample_count,
                "details": m.details,
            }
            for m in computed
        ] + perf_metrics

        return self._repo.create_evaluation_with_metrics(
            evaluation_data={
                "id": eval_id,
                "owner_id": owner_id,
                "project_id": exp["project_id"],
                "experiment_id": exp["id"],
                "run_id": run["id"],
                "execution_job_id": job["id"],
                "code_generation_version_id": run["code_generation_version_id"],
                "architecture_version_id": run["architecture_version_id"],
                "dataset_version_id": run["dataset_version_id"],
                "dataset_split_id": split["id"],
                "split_name": split_key,
                "task_type": payload.task_type,
                "domain_id": payload.domain_id,
                "is_final_test_evaluation": split_key == "test",
                "sample_count": len(records),
                "source_prediction_artifact_id": pred_art["id"],
                "per_sample_storage_uri": summary_ref.storage_uri,
                "per_sample_sha256": summary_ref.sha256,
                "evaluation_protocol": {**protocol_meta, **(payload.evaluation_protocol or {})},
                "reproducibility_fingerprint": ctx.get("reproducibility_fingerprint") or "",
                "verification_status": "verified",
            },
            metrics=metric_rows,
        )

    def get_evaluation(self, owner_id: str, evaluation_id: str) -> dict[str, Any]:
        ev = self._repo.get_evaluation(owner_id, evaluation_id)
        if ev is None:
            raise AnalysisNotFoundError(f"Evaluation '{evaluation_id}' not found.")
        return ev

    def list_run_evaluations(self, owner_id: str, run_id: str) -> list[dict[str, Any]]:
        run = self._repo.get_run(owner_id, run_id)
        if run is None:
            raise AnalysisNotFoundError(f"Experiment run '{run_id}' not found.")
        return self._repo.list_evaluations_for_run(owner_id, run["id"])

    def verify_evaluation(self, owner_id: str, evaluation_id: str) -> dict[str, Any]:
        ev = self.get_evaluation(owner_id, evaluation_id)
        pred_art = self._repo.get_artifact(owner_id, ev["source_prediction_artifact_id"]) if ev.get("source_prediction_artifact_id") else None
        mismatches: list[str] = []
        if pred_art is None:
            mismatches.append("Source prediction artifact record missing.")
        else:
            try:
                load_and_verify_prediction_bytes(
                    artifact=pred_art,
                    owner_id=owner_id,
                    project_id=ev["project_id"],
                    artifact_store=self._store(),
                )
            except Exception as exc:  # noqa: BLE001
                mismatches.append(f"Prediction artifact verification error: {exc}")

        if ev.get("per_sample_storage_uri"):
            parts = ev["per_sample_storage_uri"].replace("local://experiment_artifact/", "").split("/")
            if len(parts) == 4:
                from research_core.storage.base import StoredObjectRef

                ref = StoredObjectRef(
                    object_id=parts[2],
                    kind="experiment_artifact",
                    owner_id=owner_id,
                    project_id=ev["project_id"],
                    relative_path="/".join(parts),
                    filename=parts[3],
                    sha256=ev["per_sample_sha256"],
                    size_bytes=1,
                    storage_uri=ev["per_sample_storage_uri"],
                )
                try:
                    self._store().get_artifact(ref)
                except Exception as exc:  # noqa: BLE001
                    mismatches.append(f"Per-sample scores artifact verification failed: {exc}")

        return {
            "evaluation_id": ev["id"],
            "verified": len(mismatches) == 0,
            "mismatches": mismatches,
        }
