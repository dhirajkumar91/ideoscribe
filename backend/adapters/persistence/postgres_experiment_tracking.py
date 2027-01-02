"""Owner-scoped PostgreSQL repository for Phase 7 Experiment Tracking & Reproducibility."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session

from database.models.experiment_tracking import (
    ExperimentConfigVersion,
    ExperimentLineage,
    ExperimentMetric,
    ExperimentMetricSeries,
    ExperimentReproducibilityManifest,
    ExperimentRun,
    ResearchExperiment,
)
from database.models.research_code_workspace import CodeGenerationVersion, ResearchCodeProject
from database.models.research_dataset import DatasetSplit, DatasetVersion
from database.models.research_environment import ResearchEnvironment
from database.models.research_execution import ExecutionArtifact, ExecutionJob, ExecutionResourceSample
from database.models.research_lifecycle import ResearchHypothesis, ResearchMethodology, SolutionDesign
from database.models.research_model_design import ModelArchitectureVersion, ModelDesign
from database.models.research_workspace import ResearchProject
from database.session import SessionLocal


def _uuid(value: str | UUID) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _maybe_uuid(value: str | UUID | None) -> UUID | None:
    if not value:
        return None
    try:
        return _uuid(value)
    except ValueError:
        return None


def _exp_payload(row: ResearchExperiment) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "hypothesis_id": str(row.hypothesis_id),
        "solution_design_id": str(row.solution_design_id),
        "methodology_id": str(row.methodology_id),
        "model_design_id": str(row.model_design_id),
        "dataset_version_id": str(row.dataset_version_id),
        "dataset_split_id": str(row.dataset_split_id),
        "environment_id": str(row.environment_id),
        "research_gap_id": str(row.research_gap_id) if row.research_gap_id else None,
        "finalized_snapshot_id": str(row.finalized_snapshot_id) if row.finalized_snapshot_id else None,
        "snapshot_digest": row.snapshot_digest,
        "development_workspace_id": str(row.development_workspace_id) if row.development_workspace_id else None,
        "name": row.name,
        "description": row.description,
        "research_objective": row.research_objective,
        "framework": row.framework,
        "status": row.status,
        "current_config_version_id": str(row.current_config_version_id) if row.current_config_version_id else None,
        "tags": list(row.tags or []),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _cfg_payload(row: ExperimentConfigVersion) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "experiment_id": str(row.experiment_id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "version_number": row.version_number,
        "parent_version_id": str(row.parent_version_id) if row.parent_version_id else None,
        "architecture_version_id": str(row.architecture_version_id),
        "code_generation_version_id": str(row.code_generation_version_id),
        "dataset_version_id": str(row.dataset_version_id),
        "dataset_split_id": str(row.dataset_split_id),
        "environment_id": str(row.environment_id),
        "methodology_version": row.methodology_version,
        "configuration_json": dict(row.configuration_json or {}),
        "config_sha256": row.config_sha256,
        "change_summary": row.change_summary,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _run_payload(row: ExperimentRun) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "experiment_id": str(row.experiment_id),
        "config_version_id": str(row.config_version_id),
        "execution_job_id": str(row.execution_job_id),
        "retried_from_run_id": str(row.retried_from_run_id) if row.retried_from_run_id else None,
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "run_number": row.run_number,
        "code_generation_version_id": str(row.code_generation_version_id),
        "architecture_version_id": str(row.architecture_version_id),
        "dataset_version_id": str(row.dataset_version_id),
        "dataset_split_id": str(row.dataset_split_id),
        "environment_id": str(row.environment_id),
        "status": row.status,
        "execution_config": dict(row.execution_config or {}),
        "notes": row.notes,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _metric_payload(row: ExperimentMetric, series: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "experiment_id": str(row.experiment_id),
        "run_id": str(row.run_id),
        "execution_job_id": str(row.execution_job_id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "metric_name": row.metric_name,
        "metric_value": float(row.metric_value),
        "metric_type": row.metric_type,
        "metric_unit": row.metric_unit,
        "dataset_split": row.dataset_split,
        "evaluation_phase": row.evaluation_phase,
        "step": row.step,
        "epoch": row.epoch,
        "source_type": row.source_type,
        "verification_status": row.verification_status,
        "source_artifact_id": str(row.source_artifact_id) if row.source_artifact_id else None,
        "source_file": row.source_file,
        "used_for_selection": bool(row.used_for_selection),
        "recorded_at": row.recorded_at.isoformat() if row.recorded_at else None,
        "series": series or [],
    }


def _repro_payload(row: ExperimentReproducibilityManifest) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "experiment_id": str(row.experiment_id),
        "run_id": str(row.run_id),
        "config_version_id": str(row.config_version_id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "fingerprint_sha256": row.fingerprint_sha256,
        "manifest_json": dict(row.manifest_json or {}),
        "dimensions": dict(row.dimensions or {}),
        "missing_fields": list(row.missing_fields or []),
        "limitations": list(row.limitations or []),
        "guarantees_bit_for_bit_determinism": False,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class PostgresExperimentTrackingRepository:
    def __init__(self, session_factory: Callable[[], Session] | None = None) -> None:
        self._session_factory = session_factory or SessionLocal

    # ---- Cross-Phase Reference Lookups (owner-scoped) ----
    def resolve_project(self, owner_id: str, project_id_or_external: str) -> dict[str, Any] | None:
        with self._session_factory() as session:
            cand = _maybe_uuid(project_id_or_external)
            if cand is not None:
                stmt = select(ResearchProject).where(
                    ResearchProject.owner_id == owner_id,
                    or_(ResearchProject.id == cand, ResearchProject.external_id == project_id_or_external),
                )
            else:
                stmt = select(ResearchProject).where(
                    ResearchProject.owner_id == owner_id,
                    ResearchProject.external_id == project_id_or_external,
                )
            row = session.scalar(stmt)
            return {"id": str(row.id), "owner_id": row.owner_id, "external_id": row.external_id, "name": row.name} if row else None

    def get_hypothesis(self, owner_id: str, hypothesis_id: str) -> dict[str, Any] | None:
        hid = _maybe_uuid(hypothesis_id)
        if hid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ResearchHypothesis).where(ResearchHypothesis.owner_id == owner_id, ResearchHypothesis.id == hid))
            return {"id": str(row.id), "project_id": str(row.project_id), "status": row.status, "title": row.title} if row else None

    def get_solution_design(self, owner_id: str, solution_id: str) -> dict[str, Any] | None:
        sid = _maybe_uuid(solution_id)
        if sid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(SolutionDesign).where(SolutionDesign.owner_id == owner_id, SolutionDesign.id == sid))
            return {"id": str(row.id), "project_id": str(row.project_id), "hypothesis_id": str(row.hypothesis_id), "status": row.status} if row else None

    def get_methodology(self, owner_id: str, methodology_id: str) -> dict[str, Any] | None:
        mid = _maybe_uuid(methodology_id)
        if mid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ResearchMethodology).where(ResearchMethodology.owner_id == owner_id, ResearchMethodology.id == mid))
            return {"id": str(row.id), "project_id": str(row.project_id), "solution_design_id": str(row.solution_design_id), "version": row.version} if row else None

    def get_model_design(self, owner_id: str, design_id: str) -> dict[str, Any] | None:
        did = _maybe_uuid(design_id)
        if did is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ModelDesign).where(ModelDesign.owner_id == owner_id, ModelDesign.id == did))
            return {"id": str(row.id), "project_id": str(row.project_id), "framework": row.framework, "review_status": row.review_status} if row else None

    def get_architecture_version(self, owner_id: str, version_id: str) -> dict[str, Any] | None:
        vid = _maybe_uuid(version_id)
        if vid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ModelArchitectureVersion).where(ModelArchitectureVersion.owner_id == owner_id, ModelArchitectureVersion.id == vid))
            if row is None:
                return None
            return {
                "id": str(row.id),
                "project_id": str(row.project_id),
                "model_design_id": str(row.model_design_id),
                "is_locked": bool(row.is_locked),
                "review_status": row.review_status,
            }

    def get_code_project(self, owner_id: str, code_project_id: str) -> dict[str, Any] | None:
        cid = _maybe_uuid(code_project_id)
        if cid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ResearchCodeProject).where(ResearchCodeProject.owner_id == owner_id, ResearchCodeProject.id == cid))
            if row is None:
                return None
            return {
                "id": str(row.id),
                "project_id": str(row.project_id),
                "model_design_id": str(row.model_design_id),
                "framework": row.framework,
                "review_status": row.review_status,
            }

    def get_code_version(self, owner_id: str, code_project_id: str, *, version_id: str) -> dict[str, Any] | None:
        cpid = _maybe_uuid(code_project_id)
        vid = _maybe_uuid(version_id)
        if cpid is None or vid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(CodeGenerationVersion).where(
                    CodeGenerationVersion.owner_id == owner_id,
                    CodeGenerationVersion.code_project_id == cpid,
                    CodeGenerationVersion.id == vid,
                )
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "code_project_id": str(row.code_project_id),
                "project_id": str(row.project_id),
                "status": row.status,
                "is_approved": bool(row.is_approved),
                "manifest": row.manifest or {},
                "files_snapshot": row.files_snapshot or {},
                "validation_report": row.validation_report or {},
            }

    def get_code_version_by_id(self, owner_id: str, version_id: str) -> dict[str, Any] | None:
        vid = _maybe_uuid(version_id)
        if vid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(CodeGenerationVersion).where(
                    CodeGenerationVersion.owner_id == owner_id,
                    CodeGenerationVersion.id == vid,
                )
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "code_project_id": str(row.code_project_id),
                "project_id": str(row.project_id),
                "status": row.status,
                "is_approved": bool(row.is_approved),
                "manifest": row.manifest or {},
                "files_snapshot": row.files_snapshot or {},
                "validation_report": row.validation_report or {},
            }

    def get_dataset_version(self, owner_id: str, version_id: str) -> dict[str, Any] | None:
        vid = _maybe_uuid(version_id)
        if vid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(DatasetVersion).where(DatasetVersion.owner_id == owner_id, DatasetVersion.id == vid))
            if row is None:
                return None
            return {
                "id": str(row.id),
                "dataset_id": str(row.dataset_id),
                "project_id": str(row.project_id),
                "sha256": row.sha256,
                "manifest": row.manifest or {},
                "is_locked": bool(row.is_locked),
            }

    def get_dataset_split(self, owner_id: str, split_id: str) -> dict[str, Any] | None:
        sid = _maybe_uuid(split_id)
        if sid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(DatasetSplit).where(DatasetSplit.owner_id == owner_id, DatasetSplit.id == sid))
            if row is None:
                return None
            return {
                "id": str(row.id),
                "version_id": str(row.version_id),
                "project_id": str(row.project_id),
                "strategy": row.strategy,
                "random_seed": row.random_seed,
                "split_assignments": row.split_assignments or {},
                "leakage_check_passed": bool(row.leakage_check_passed),
                "status": row.status,
            }

    def get_environment(self, owner_id: str, environment_id: str) -> dict[str, Any] | None:
        eid = _maybe_uuid(environment_id)
        if eid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ResearchEnvironment).where(ResearchEnvironment.owner_id == owner_id, ResearchEnvironment.id == eid))
            if row is None:
                return None
            return {
                "id": str(row.id),
                "project_id": str(row.project_id) if row.project_id else None,
                "operating_system": row.operating_system,
                "python_version": row.python_version,
                "framework": row.framework,
                "framework_version": row.framework_version,
                "compute_provider": row.compute_provider,
                "device_type": row.device_type,
                "validation_status": row.validation_status,
                "is_active": bool(row.is_active),
            }

    def get_execution_job(self, owner_id: str, job_id: str) -> dict[str, Any] | None:
        jid = _maybe_uuid(job_id)
        if jid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ExecutionJob).where(ExecutionJob.owner_id == owner_id, ExecutionJob.id == jid))
            if row is None:
                return None
            return {
                "id": str(row.id),
                "status": row.status,
                "framework": row.framework,
                "execution_config": row.execution_config or {},
                "resource_policy": row.resource_policy or {},
                "execution_provenance": row.execution_provenance or {},
                "output_manifest": row.output_manifest or {},
                "started_at": row.started_at.isoformat() if row.started_at else None,
                "finished_at": row.finished_at.isoformat() if row.finished_at else None,
                "duration_seconds": row.duration_seconds,
                "exit_code": row.exit_code,
                "failure_category": row.failure_category,
                "error_summary": row.error_summary,
            }

    def get_artifact(self, owner_id: str, artifact_id: str) -> dict[str, Any] | None:
        aid = _maybe_uuid(artifact_id)
        if aid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ExecutionArtifact).where(ExecutionArtifact.owner_id == owner_id, ExecutionArtifact.id == aid))
            if row is None:
                return None
            return {
                "id": str(row.id),
                "job_id": str(row.job_id),
                "project_id": str(row.project_id),
                "owner_id": row.owner_id,
                "relative_path": row.relative_path,
                "artifact_type": row.artifact_type,
                "size_bytes": int(row.size_bytes),
                "sha256": row.sha256,
                "media_type": row.media_type,
                "storage_uri": row.storage_uri,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }

    def list_artifacts_for_job(self, owner_id: str, job_id: str) -> list[dict[str, Any]]:
        jid = _maybe_uuid(job_id)
        if jid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExecutionArtifact)
                .where(ExecutionArtifact.owner_id == owner_id, ExecutionArtifact.job_id == jid)
                .order_by(ExecutionArtifact.created_at)
            ).all()
            return [
                {
                    "id": str(r.id),
                    "job_id": str(r.job_id),
                    "relative_path": r.relative_path,
                    "artifact_type": r.artifact_type,
                    "size_bytes": int(r.size_bytes),
                    "sha256": r.sha256,
                    "media_type": r.media_type,
                    "storage_uri": r.storage_uri,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ]

    def list_resource_samples_for_job(self, owner_id: str, job_id: str) -> list[dict[str, Any]]:
        jid = _maybe_uuid(job_id)
        if jid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExecutionResourceSample)
                .where(ExecutionResourceSample.owner_id == owner_id, ExecutionResourceSample.job_id == jid)
                .order_by(ExecutionResourceSample.recorded_at)
            ).all()
            return [
                {"container_usage": r.container_usage or {}, "container_limits": r.container_limits or {}}
                for r in rows
            ]

    # ---- Experiments & Immutable Config Versions ----
    def create_experiment_with_initial_config(
        self,
        *,
        experiment_data: dict[str, Any],
        config_data: dict[str, Any],
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                from database.models.research_lifecycle import ResearchHypothesis as _RH
                from database.models.research_model_design import ModelDesign as _MD

                hyp_row = session.get(_RH, _uuid(experiment_data["hypothesis_id"]))
                md_row = session.get(_MD, _uuid(experiment_data["model_design_id"]))
                exp = ResearchExperiment(
                    owner_id=experiment_data["owner_id"],
                    project_id=_uuid(experiment_data["project_id"]),
                    hypothesis_id=_uuid(experiment_data["hypothesis_id"]),
                    solution_design_id=_uuid(experiment_data["solution_design_id"]),
                    methodology_id=_uuid(experiment_data["methodology_id"]),
                    model_design_id=_uuid(experiment_data["model_design_id"]),
                    dataset_version_id=_uuid(experiment_data["dataset_version_id"]),
                    dataset_split_id=_uuid(experiment_data["dataset_split_id"]),
                    environment_id=_uuid(experiment_data["environment_id"]),
                    research_gap_id=_maybe_uuid(experiment_data.get("research_gap_id")) or (md_row.research_gap_id if md_row else None) or (hyp_row.research_gap_id if hyp_row else None),
                    finalized_snapshot_id=_maybe_uuid(experiment_data.get("finalized_snapshot_id")) or (md_row.finalized_snapshot_id if md_row else None) or (hyp_row.finalized_snapshot_id if hyp_row else None),
                    snapshot_digest=experiment_data.get("snapshot_digest") or (md_row.snapshot_digest if md_row else None) or (hyp_row.snapshot_digest if hyp_row else None),
                    development_workspace_id=_maybe_uuid(experiment_data.get("development_workspace_id")) or (md_row.development_workspace_id if md_row else None) or (hyp_row.development_workspace_id if hyp_row else None),
                    name=experiment_data["name"],
                    description=experiment_data["description"],
                    research_objective=experiment_data["research_objective"],
                    framework=experiment_data["framework"],
                    status=experiment_data.get("status", "active"),
                    tags=list(experiment_data.get("tags") or []),
                )
                session.add(exp)
                session.flush()

                cfg = ExperimentConfigVersion(
                    experiment_id=exp.id,
                    project_id=exp.project_id,
                    owner_id=exp.owner_id,
                    version_number=config_data["version_number"],
                    parent_version_id=None,
                    architecture_version_id=_uuid(config_data["architecture_version_id"]),
                    code_generation_version_id=_uuid(config_data["code_generation_version_id"]),
                    dataset_version_id=_uuid(config_data["dataset_version_id"]),
                    dataset_split_id=_uuid(config_data["dataset_split_id"]),
                    environment_id=_uuid(config_data["environment_id"]),
                    methodology_version=config_data.get("methodology_version"),
                    configuration_json=dict(config_data["configuration_json"]),
                    config_sha256=config_data["config_sha256"],
                    change_summary=config_data["change_summary"],
                )
                session.add(cfg)
                session.flush()
                exp.current_config_version_id = cfg.id
                session.flush()
                return {**_exp_payload(exp), "config_versions": [_cfg_payload(cfg)], "runs": []}

    def list_experiments(self, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ResearchExperiment)
                .where(ResearchExperiment.owner_id == owner_id, ResearchExperiment.project_id == _uuid(project_id))
                .order_by(desc(ResearchExperiment.created_at))
            ).all()
            return [_exp_payload(r) for r in rows]

    def get_experiment(self, owner_id: str, experiment_id: str) -> dict[str, Any] | None:
        eid = _maybe_uuid(experiment_id)
        if eid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ResearchExperiment).where(ResearchExperiment.owner_id == owner_id, ResearchExperiment.id == eid))
            return _exp_payload(row) if row else None

    def update_experiment_metadata(self, owner_id: str, experiment_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ResearchExperiment).where(ResearchExperiment.owner_id == owner_id, ResearchExperiment.id == _uuid(experiment_id))
                )
                if row is None:
                    raise ValueError(f"Experiment '{experiment_id}' not found.")
                for k in ("name", "description", "research_objective", "status", "tags"):
                    if k in updates:
                        setattr(row, k, updates[k])
                row.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _exp_payload(row)

    def append_config_version(self, owner_id: str, experiment_id: str, record: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                exp = session.scalar(
                    select(ResearchExperiment).where(ResearchExperiment.owner_id == owner_id, ResearchExperiment.id == _uuid(experiment_id))
                )
                if exp is None:
                    raise ValueError(f"Experiment '{experiment_id}' not found.")
                cfg = ExperimentConfigVersion(
                    experiment_id=exp.id,
                    project_id=exp.project_id,
                    owner_id=owner_id,
                    version_number=record["version_number"],
                    parent_version_id=_maybe_uuid(record.get("parent_version_id")),
                    architecture_version_id=_uuid(record["architecture_version_id"]),
                    code_generation_version_id=_uuid(record["code_generation_version_id"]),
                    dataset_version_id=_uuid(record["dataset_version_id"]),
                    dataset_split_id=_uuid(record["dataset_split_id"]),
                    environment_id=_uuid(record["environment_id"]),
                    methodology_version=record.get("methodology_version"),
                    configuration_json=dict(record["configuration_json"]),
                    config_sha256=record["config_sha256"],
                    change_summary=record["change_summary"],
                )
                session.add(cfg)
                session.flush()
                exp.current_config_version_id = cfg.id
                exp.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _cfg_payload(cfg)

    def list_config_versions(self, owner_id: str, experiment_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExperimentConfigVersion)
                .where(
                    ExperimentConfigVersion.owner_id == owner_id,
                    ExperimentConfigVersion.experiment_id == _uuid(experiment_id),
                )
                .order_by(desc(ExperimentConfigVersion.version_number))
            ).all()
            return [_cfg_payload(r) for r in rows]

    def get_config_version(self, owner_id: str, experiment_id: str, version_id: str) -> dict[str, Any] | None:
        vid = _maybe_uuid(version_id)
        eid = _maybe_uuid(experiment_id)
        if vid is None or eid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ExperimentConfigVersion).where(
                    ExperimentConfigVersion.owner_id == owner_id,
                    ExperimentConfigVersion.experiment_id == eid,
                    ExperimentConfigVersion.id == vid,
                )
            )
            return _cfg_payload(row) if row else None

    # ---- Experiment Runs ----
    def create_run(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                eid = _uuid(data["experiment_id"])
                max_num = session.scalar(select(func.max(ExperimentRun.run_number)).where(ExperimentRun.experiment_id == eid)) or 0
                run = ExperimentRun(
                    experiment_id=eid,
                    config_version_id=_uuid(data["config_version_id"]),
                    execution_job_id=_uuid(data["execution_job_id"]),
                    retried_from_run_id=_maybe_uuid(data.get("retried_from_run_id")),
                    project_id=_uuid(data["project_id"]),
                    owner_id=data["owner_id"],
                    run_number=int(max_num) + 1,
                    code_generation_version_id=_uuid(data["code_generation_version_id"]),
                    architecture_version_id=_uuid(data["architecture_version_id"]),
                    dataset_version_id=_uuid(data["dataset_version_id"]),
                    dataset_split_id=_uuid(data["dataset_split_id"]),
                    environment_id=_uuid(data["environment_id"]),
                    status=data["status"],
                    execution_config=dict(data["execution_config"]),
                    notes=data.get("notes") or "",
                )
                session.add(run)
                session.flush()
                return _run_payload(run)

    def get_run(self, owner_id: str, run_id: str) -> dict[str, Any] | None:
        rid = _maybe_uuid(run_id)
        if rid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ExperimentRun).where(ExperimentRun.owner_id == owner_id, ExperimentRun.id == rid))
            return _run_payload(row) if row else None

    def list_runs_for_experiment(self, owner_id: str, experiment_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExperimentRun)
                .where(ExperimentRun.owner_id == owner_id, ExperimentRun.experiment_id == _uuid(experiment_id))
                .order_by(desc(ExperimentRun.run_number))
            ).all()
            return [_run_payload(r) for r in rows]

    def sync_run_from_job(self, run_id: str, job: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = session.get(ExperimentRun, _uuid(run_id))
                if row is None:
                    raise ValueError(f"ExperimentRun '{run_id}' not found.")
                row.status = job["status"]
                row.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _run_payload(row)

    # ---- Metrics & Time-Series ----
    def create_metric(self, data: dict[str, Any], *, series_points: list[dict[str, Any]]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                metric = ExperimentMetric(
                    experiment_id=_uuid(data["experiment_id"]),
                    run_id=_uuid(data["run_id"]),
                    execution_job_id=_uuid(data["execution_job_id"]),
                    project_id=_uuid(data["project_id"]),
                    owner_id=data["owner_id"],
                    metric_name=data["metric_name"],
                    metric_value=float(data["metric_value"]),
                    metric_type=data["metric_type"],
                    metric_unit=data["metric_unit"],
                    dataset_split=data["dataset_split"],
                    evaluation_phase=data["evaluation_phase"],
                    step=data.get("step"),
                    epoch=data.get("epoch"),
                    source_type=data["source_type"],
                    verification_status=data["verification_status"],
                    source_artifact_id=_maybe_uuid(data.get("source_artifact_id")),
                    source_file=data.get("source_file") or "",
                    used_for_selection=bool(data.get("used_for_selection", False)),
                )
                session.add(metric)
                session.flush()
                saved_pts: list[dict[str, Any]] = []
                for idx, pt in enumerate(series_points):
                    row_pt = ExperimentMetricSeries(
                        metric_id=metric.id,
                        run_id=metric.run_id,
                        owner_id=metric.owner_id,
                        point_index=idx,
                        step=pt.get("step"),
                        epoch=pt.get("epoch"),
                        value=float(pt["value"]),
                    )
                    session.add(row_pt)
                    saved_pts.append({"point_index": idx, "step": row_pt.step, "epoch": row_pt.epoch, "value": row_pt.value})
                session.flush()
                return _metric_payload(metric, saved_pts)

    def _attach_series(self, session: Session, metrics: list[ExperimentMetric]) -> list[dict[str, Any]]:
        if not metrics:
            return []
        metric_ids = [m.id for m in metrics]
        pts = session.scalars(
            select(ExperimentMetricSeries)
            .where(ExperimentMetricSeries.metric_id.in_(metric_ids))
            .order_by(asc(ExperimentMetricSeries.point_index))
        ).all()
        by_metric: dict[UUID, list[dict[str, Any]]] = {}
        for p in pts:
            by_metric.setdefault(p.metric_id, []).append({"point_index": p.point_index, "step": p.step, "epoch": p.epoch, "value": float(p.value)})
        return [_metric_payload(m, by_metric.get(m.id, [])) for m in metrics]

    def list_metrics_for_run(self, owner_id: str, run_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExperimentMetric)
                .where(ExperimentMetric.owner_id == owner_id, ExperimentMetric.run_id == _uuid(run_id))
                .order_by(asc(ExperimentMetric.recorded_at))
            ).all()
            return self._attach_series(session, list(rows))

    def list_metrics_for_experiment(self, owner_id: str, experiment_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExperimentMetric)
                .where(ExperimentMetric.owner_id == owner_id, ExperimentMetric.experiment_id == _uuid(experiment_id))
                .order_by(asc(ExperimentMetric.recorded_at))
            ).all()
            return self._attach_series(session, list(rows))

    # ---- Lineage ----
    def list_lineage_edges(self, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExperimentLineage)
                .where(ExperimentLineage.owner_id == owner_id, ExperimentLineage.project_id == _uuid(project_id))
                .order_by(asc(ExperimentLineage.created_at))
            ).all()
            return [
                {
                    "id": str(r.id),
                    "project_id": str(r.project_id),
                    "parent_experiment_id": str(r.parent_experiment_id),
                    "child_experiment_id": str(r.child_experiment_id),
                    "relationship_type": r.relationship_type,
                    "rationale": r.rationale,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ]

    def create_lineage_edge(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                edge = ExperimentLineage(
                    owner_id=data["owner_id"],
                    project_id=_uuid(data["project_id"]),
                    parent_experiment_id=_uuid(data["parent_experiment_id"]),
                    child_experiment_id=_uuid(data["child_experiment_id"]),
                    relationship_type=data["relationship_type"],
                    rationale=data.get("rationale") or "",
                )
                session.add(edge)
                session.flush()
                return {
                    "id": str(edge.id),
                    "project_id": str(edge.project_id),
                    "parent_experiment_id": str(edge.parent_experiment_id),
                    "child_experiment_id": str(edge.child_experiment_id),
                    "relationship_type": edge.relationship_type,
                    "rationale": edge.rationale,
                    "created_at": edge.created_at.isoformat() if edge.created_at else None,
                }

    # ---- Reproducibility Manifests ----
    def get_reproducibility_manifest(self, owner_id: str, run_id: str) -> dict[str, Any] | None:
        with self._session_factory() as session:
            row = session.scalar(
                select(ExperimentReproducibilityManifest).where(
                    ExperimentReproducibilityManifest.owner_id == owner_id,
                    ExperimentReproducibilityManifest.run_id == _uuid(run_id),
                )
            )
            return _repro_payload(row) if row else None

    def upsert_reproducibility_manifest(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                existing = session.scalar(
                    select(ExperimentReproducibilityManifest).where(
                        ExperimentReproducibilityManifest.run_id == _uuid(data["run_id"])
                    )
                )
                if existing is None:
                    row = ExperimentReproducibilityManifest(
                        experiment_id=_uuid(data["experiment_id"]),
                        run_id=_uuid(data["run_id"]),
                        config_version_id=_uuid(data["config_version_id"]),
                        project_id=_uuid(data["project_id"]),
                        owner_id=data["owner_id"],
                        fingerprint_sha256=data["fingerprint_sha256"],
                        manifest_json=dict(data["manifest_json"]),
                        dimensions=dict(data["dimensions"]),
                        missing_fields=list(data["missing_fields"]),
                        limitations=list(data["limitations"]),
                    )
                    session.add(row)
                    session.flush()
                    return _repro_payload(row)
                existing.fingerprint_sha256 = data["fingerprint_sha256"]
                existing.manifest_json = dict(data["manifest_json"])
                existing.dimensions = dict(data["dimensions"])
                existing.missing_fields = list(data["missing_fields"])
                existing.limitations = list(data["limitations"])
                existing.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _repro_payload(existing)
