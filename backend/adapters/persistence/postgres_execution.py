"""Owner-scoped durable PostgreSQL repository and atomic job queue for Phase 6."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import desc, or_, select, update
from sqlalchemy.orm import Session

from database.models.research_code_workspace import CodeGenerationVersion, ResearchCodeProject
from database.models.research_dataset import DatasetSplit, DatasetVersion
from database.models.research_environment import ResearchEnvironment
from database.models.research_execution import (
    ExecutionArtifact,
    ExecutionEnvironmentImage,
    ExecutionEvent,
    ExecutionJob,
    ExecutionLogEntry,
    ExecutionResourceSample,
)
from database.models.research_lifecycle import ResearchMethodology
from database.models.research_model_design import ModelArchitectureVersion, ModelDesign
from database.models.research_workspace import ResearchProject
from database.session import SessionLocal
from research_core.exceptions import ResearchInputValidationError
from research_core.schemas.execution import can_transition


def _uuid(value: str | UUID) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _maybe_uuid(value: str | UUID | None) -> UUID | None:
    if not value:
        return None
    try:
        return _uuid(value)
    except ValueError:
        return None


def _job_payload(row: ExecutionJob) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "code_project_id": str(row.code_project_id),
        "code_generation_version_id": str(row.code_generation_version_id),
        "architecture_version_id": str(row.architecture_version_id) if row.architecture_version_id else None,
        "dataset_version_id": str(row.dataset_version_id) if row.dataset_version_id else None,
        "dataset_split_id": str(row.dataset_split_id) if row.dataset_split_id else None,
        "methodology_id": str(row.methodology_id),
        "environment_id": str(row.environment_id),
        "retried_from_job_id": str(row.retried_from_job_id) if row.retried_from_job_id else None,
        "framework": row.framework,
        "status": row.status,
        "execution_config": row.execution_config or {},
        "resource_policy": row.resource_policy or {},
        "sandbox_id": row.sandbox_id,
        "worker_id": row.worker_id,
        "heartbeat_at": row.heartbeat_at.isoformat() if row.heartbeat_at else None,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "duration_seconds": row.duration_seconds,
        "exit_code": row.exit_code,
        "failure_category": row.failure_category,
        "error_summary": row.error_summary,
        "cancellation_reason": row.cancellation_reason,
        "execution_provenance": row.execution_provenance or {},
        "output_manifest": row.output_manifest or {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class PostgresExecutionRepository:
    def __init__(self, session_factory: Callable[[], Session] | None = None) -> None:
        self._session_factory = session_factory or SessionLocal

    # ---- Pre-flight read lookups (owner-scoped) ----
    def resolve_project(self, owner_id: str, project_id_or_external: str) -> dict[str, Any] | None:
        with self._session_factory() as session:
            candidate_uuid = _maybe_uuid(project_id_or_external)
            if candidate_uuid is not None:
                stmt = select(ResearchProject).where(
                    ResearchProject.owner_id == owner_id,
                    or_(ResearchProject.id == candidate_uuid, ResearchProject.external_id == project_id_or_external),
                )
            else:
                stmt = select(ResearchProject).where(
                    ResearchProject.owner_id == owner_id,
                    ResearchProject.external_id == project_id_or_external,
                )
            row = session.scalar(stmt)
            return {"id": str(row.id), "owner_id": row.owner_id, "external_id": row.external_id, "name": row.name} if row else None

    def get_code_project(self, owner_id: str, code_project_id: str) -> dict[str, Any] | None:
        cpid = _maybe_uuid(code_project_id)
        if cpid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ResearchCodeProject).where(ResearchCodeProject.owner_id == owner_id, ResearchCodeProject.id == cpid))
            if row is None:
                return None
            return {
                "id": str(row.id),
                "owner_id": row.owner_id,
                "project_id": str(row.project_id),
                "model_design_id": str(row.model_design_id),
                "architecture_version_id": str(row.architecture_version_id) if row.architecture_version_id else None,
                "dataset_version_id": str(row.dataset_version_id) if row.dataset_version_id else None,
                "methodology_id": str(row.methodology_id),
                "name": row.name,
                "framework": row.framework,
                "current_version_number": row.current_version_number,
                "validation_status": row.validation_status,
                "review_status": row.review_status,
            }

    def get_code_version(self, owner_id: str, code_project_id: str, version_id: str | None = None, *, version_number: int | None = None) -> dict[str, Any] | None:
        cpid = _maybe_uuid(code_project_id)
        if cpid is None:
            return None
        with self._session_factory() as session:
            stmt = select(CodeGenerationVersion).where(
                CodeGenerationVersion.owner_id == owner_id,
                CodeGenerationVersion.code_project_id == cpid,
            )
            if version_id:
                vid = _maybe_uuid(version_id)
                if vid is None:
                    return None
                stmt = stmt.where(CodeGenerationVersion.id == vid)
            elif version_number is not None:
                stmt = stmt.where(CodeGenerationVersion.version_number == version_number)
            else:
                stmt = stmt.order_by(desc(CodeGenerationVersion.version_number)).limit(1)
            row = session.scalar(stmt)
            if row is None:
                return None
            return {
                "id": str(row.id),
                "code_project_id": str(row.code_project_id),
                "owner_id": row.owner_id,
                "project_id": str(row.project_id),
                "version_number": row.version_number,
                "status": row.status,
                "is_approved": bool(row.is_approved),
                "manifest": row.manifest or {},
                "files_snapshot": row.files_snapshot or {},
                "validation_report": row.validation_report or {},
            }

    def get_model_design(self, owner_id: str, model_design_id: str) -> dict[str, Any] | None:
        did = _maybe_uuid(model_design_id)
        if did is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ModelDesign).where(ModelDesign.owner_id == owner_id, ModelDesign.id == did))
            if row is None:
                return None
            return {
                "id": str(row.id),
                "project_id": str(row.project_id),
                "owner_id": row.owner_id,
                "framework": row.framework,
                "review_status": row.review_status,
                "validation_report": row.validation_report or {},
            }

    def get_architecture_version(self, owner_id: str, version_id: str) -> dict[str, Any] | None:
        vid = _maybe_uuid(version_id)
        if vid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ModelArchitectureVersion).where(ModelArchitectureVersion.owner_id == owner_id, ModelArchitectureVersion.id == vid))
            return {"id": str(row.id), "is_locked": bool(row.is_locked), "review_status": row.review_status} if row else None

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
                "owner_id": row.owner_id,
                "version_number": row.version_number,
                "storage_uri": row.storage_uri,
                "relative_path": row.relative_path,
                "filename": row.filename,
                "sha256": row.sha256,
                "size_bytes": int(row.size_bytes),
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
                "owner_id": row.owner_id,
                "strategy": row.strategy,
                "random_seed": row.random_seed,
                "split_assignments": row.split_assignments or {},
                "leakage_check_passed": bool(row.leakage_check_passed),
                "status": row.status,
            }

    def get_methodology(self, owner_id: str, methodology_id: str) -> dict[str, Any] | None:
        mid = _maybe_uuid(methodology_id)
        if mid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ResearchMethodology).where(ResearchMethodology.owner_id == owner_id, ResearchMethodology.id == mid))
            if row is None:
                return None
            return {"id": str(row.id), "project_id": str(row.project_id), "owner_id": row.owner_id, "version": row.version}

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
                "owner_id": row.owner_id,
                "project_id": str(row.project_id) if row.project_id else None,
                "framework": row.framework,
                "device_type": row.device_type,
                "validation_status": row.validation_status,
                "is_active": bool(row.is_active),
                "environment_config": row.environment_config or {},
            }

    # ---- Job CRUD, State Transitions, Atomic Queue & Stale Recovery ----
    def create_job(self, data: dict[str, Any], *, initial_event_message: str = "Execution job queued") -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                job = ExecutionJob(
                    owner_id=data["owner_id"],
                    project_id=_uuid(data["project_id"]),
                    code_project_id=_uuid(data["code_project_id"]),
                    code_generation_version_id=_uuid(data["code_generation_version_id"]),
                    architecture_version_id=_maybe_uuid(data.get("architecture_version_id")),
                    dataset_version_id=_maybe_uuid(data.get("dataset_version_id")),
                    dataset_split_id=_maybe_uuid(data.get("dataset_split_id")),
                    methodology_id=_uuid(data["methodology_id"]),
                    environment_id=_uuid(data["environment_id"]),
                    retried_from_job_id=_maybe_uuid(data.get("retried_from_job_id")),
                    framework=data["framework"],
                    status=data.get("status", "queued"),
                    execution_config=dict(data["execution_config"]),
                    resource_policy=dict(data["resource_policy"]),
                    execution_provenance=dict(data.get("execution_provenance") or {}),
                )
                session.add(job)
                session.flush()
                session.add(
                    ExecutionEvent(
                        job_id=job.id,
                        project_id=job.project_id,
                        owner_id=job.owner_id,
                        from_status="pending",
                        to_status=job.status,
                        message=initial_event_message,
                        details={},
                    )
                )
                session.flush()
                return _job_payload(job)

    def get_job(self, owner_id: str, job_id: str) -> dict[str, Any] | None:
        jid = _maybe_uuid(job_id)
        if jid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(select(ExecutionJob).where(ExecutionJob.owner_id == owner_id, ExecutionJob.id == jid))
            return _job_payload(row) if row else None

    def get_job_internal(self, job_id: str) -> dict[str, Any] | None:
        jid = _maybe_uuid(job_id)
        if jid is None:
            return None
        with self._session_factory() as session:
            row = session.get(ExecutionJob, jid)
            return _job_payload(row) if row else None

    def list_jobs(self, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExecutionJob)
                .where(ExecutionJob.owner_id == owner_id, ExecutionJob.project_id == _uuid(project_id))
                .order_by(desc(ExecutionJob.created_at))
            ).all()
            return [_job_payload(r) for r in rows]

    def transition_job(
        self,
        job_id: str,
        *,
        to_status: str,
        message: str = "",
        details: dict[str, Any] | None = None,
        owner_id: str | None = None,
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                stmt = select(ExecutionJob).where(ExecutionJob.id == _uuid(job_id))
                if owner_id is not None:
                    stmt = stmt.where(ExecutionJob.owner_id == owner_id)
                row = session.scalar(stmt)
                if row is None:
                    raise ValueError(f"ExecutionJob '{job_id}' not found.")
                if not can_transition(row.status, to_status):
                    raise ResearchInputValidationError(
                        f"Invalid execution state transition: '{row.status}' -> '{to_status}'."
                    )
                prev_status = row.status
                now = datetime.now(timezone.utc)
                row.status = to_status
                row.updated_at = now
                if to_status == "running" and row.started_at is None:
                    row.started_at = now
                if to_status in {"succeeded", "failed", "timed_out", "cancelled", "rejected"} and row.finished_at is None:
                    row.finished_at = now
                for k, v in (fields or {}).items():
                    if hasattr(row, k):
                        setattr(row, k, v)
                session.add(
                    ExecutionEvent(
                        job_id=row.id,
                        project_id=row.project_id,
                        owner_id=row.owner_id,
                        from_status=prev_status,
                        to_status=to_status,
                        message=message,
                        details=dict(details or {}),
                    )
                )
                session.flush()
                return _job_payload(row)

    def claim_next_queued_job(self, worker_id: str) -> dict[str, Any] | None:
        """Atomically claim one queued job; concurrent workers cannot claim the same row."""
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            with session.begin():
                bind = session.get_bind()
                stmt = select(ExecutionJob.id).where(ExecutionJob.status == "queued").order_by(ExecutionJob.created_at).limit(1)
                if bind and bind.dialect.name == "postgresql":
                    stmt = stmt.with_for_update(skip_locked=True)
                candidate_id = session.scalar(stmt)
                if candidate_id is None:
                    return None

                upd = (
                    update(ExecutionJob)
                    .where(ExecutionJob.id == candidate_id, ExecutionJob.status == "queued")
                    .values(status="preparing", worker_id=worker_id, heartbeat_at=now, updated_at=now)
                )
                res = session.execute(upd)
                if res.rowcount != 1:
                    return None
                row = session.get(ExecutionJob, candidate_id)
                if row is None:
                    return None
                session.add(
                    ExecutionEvent(
                        job_id=row.id,
                        project_id=row.project_id,
                        owner_id=row.owner_id,
                        from_status="queued",
                        to_status="preparing",
                        message=f"Claimed by worker '{worker_id}'",
                        details={"worker_id": worker_id},
                    )
                )
                session.flush()
                return _job_payload(row)

    def heartbeat_job(self, job_id: str, worker_id: str) -> None:
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            with session.begin():
                session.execute(
                    update(ExecutionJob)
                    .where(ExecutionJob.id == _uuid(job_id), ExecutionJob.worker_id == worker_id)
                    .values(heartbeat_at=now, updated_at=now)
                )

    def recover_stale_jobs(self, *, stale_after_seconds: int = 120) -> list[str]:
        """Mark stale preparing/running jobs whose worker heartbeat expired as worker_interrupted."""
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=stale_after_seconds)
        now = datetime.now(timezone.utc)
        recovered_ids: list[str] = []
        with self._session_factory() as session:
            with session.begin():
                stale_rows = session.scalars(
                    select(ExecutionJob).where(
                        ExecutionJob.status.in_(("preparing", "running")),
                        or_(
                            ExecutionJob.heartbeat_at.is_(None),
                            ExecutionJob.heartbeat_at < cutoff,
                        ),
                    )
                ).all()
                for row in stale_rows:
                    prev = row.status
                    row.status = "worker_interrupted"
                    row.failure_category = "worker_interrupted"
                    row.error_summary = "Execution worker stopped sending heartbeats and was marked interrupted."
                    row.finished_at = now
                    row.updated_at = now
                    session.add(
                        ExecutionEvent(
                            job_id=row.id,
                            project_id=row.project_id,
                            owner_id=row.owner_id,
                            from_status=prev,
                            to_status="worker_interrupted",
                            message="Recovered stale job after worker heartbeat expiration.",
                            details={"previous_worker": row.worker_id},
                        )
                    )
                    recovered_ids.append(str(row.id))
        return recovered_ids

    # ---- Logs, Events, Artifacts, Resource Samples & Environment Image Cache ----
    def append_log_entries(self, *, job_id: str, project_id: str, owner_id: str, entries: list[dict[str, Any]]) -> None:
        if not entries:
            return
        with self._session_factory() as session:
            with session.begin():
                for entry in entries:
                    session.add(
                        ExecutionLogEntry(
                            job_id=_uuid(job_id),
                            project_id=_uuid(project_id),
                            owner_id=owner_id,
                            seq=int(entry["seq"]),
                            stream=entry["stream"],
                            content=entry["content"],
                            redacted=bool(entry.get("redacted", False)),
                        )
                    )

    def list_logs(self, owner_id: str, job_id: str, *, after_seq: int = 0, limit: int = 100) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExecutionLogEntry)
                .where(
                    ExecutionLogEntry.owner_id == owner_id,
                    ExecutionLogEntry.job_id == _uuid(job_id),
                    ExecutionLogEntry.seq > after_seq,
                )
                .order_by(ExecutionLogEntry.seq)
                .limit(limit)
            ).all()
            return [
                {
                    "seq": r.seq,
                    "stream": r.stream,
                    "content": r.content,
                    "redacted": bool(r.redacted),
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ]

    def list_events(self, owner_id: str, job_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExecutionEvent)
                .where(ExecutionEvent.owner_id == owner_id, ExecutionEvent.job_id == _uuid(job_id))
                .order_by(ExecutionEvent.created_at)
            ).all()
            return [
                {
                    "id": str(r.id),
                    "from_status": r.from_status,
                    "to_status": r.to_status,
                    "message": r.message,
                    "details": r.details or {},
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ]

    def save_artifacts(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not items:
            return []
        with self._session_factory() as session:
            with session.begin():
                for item in items:
                    session.add(
                        ExecutionArtifact(
                            id=_uuid(item["id"]),
                            job_id=_uuid(item["job_id"]),
                            project_id=_uuid(item["project_id"]),
                            owner_id=item["owner_id"],
                            relative_path=item["relative_path"],
                            artifact_type=item["artifact_type"],
                            size_bytes=item["size_bytes"],
                            sha256=item["sha256"],
                            media_type=item["media_type"],
                            storage_uri=item["storage_uri"],
                        )
                    )
        return items

    def list_artifacts(self, owner_id: str, job_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExecutionArtifact)
                .where(ExecutionArtifact.owner_id == owner_id, ExecutionArtifact.job_id == _uuid(job_id))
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

    def get_artifact(self, owner_id: str, job_id: str, artifact_id: str) -> dict[str, Any] | None:
        aid = _maybe_uuid(artifact_id)
        jid = _maybe_uuid(job_id)
        if aid is None or jid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ExecutionArtifact).where(
                    ExecutionArtifact.owner_id == owner_id,
                    ExecutionArtifact.job_id == jid,
                    ExecutionArtifact.id == aid,
                )
            )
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

    def save_resource_samples(self, *, job_id: str, project_id: str, owner_id: str, samples: list[dict[str, Any]]) -> None:
        if not samples:
            return
        with self._session_factory() as session:
            with session.begin():
                for sample in samples:
                    session.add(
                        ExecutionResourceSample(
                            job_id=_uuid(job_id),
                            project_id=_uuid(project_id),
                            owner_id=owner_id,
                            host_availability=dict(sample.get("host_availability") or {}),
                            container_limits=dict(sample.get("container_limits") or {}),
                            container_usage=dict(sample.get("container_usage") or {}),
                        )
                    )

    def list_resource_samples(self, owner_id: str, job_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ExecutionResourceSample)
                .where(ExecutionResourceSample.owner_id == owner_id, ExecutionResourceSample.job_id == _uuid(job_id))
                .order_by(ExecutionResourceSample.recorded_at)
            ).all()
            return [
                {
                    "recorded_at": r.recorded_at.isoformat() if r.recorded_at else None,
                    "host_availability": r.host_availability or {},
                    "container_limits": r.container_limits or {},
                    "container_usage": r.container_usage or {},
                }
                for r in rows
            ]

    def get_cached_image(self, environment_id: str, dependency_hash: str) -> dict[str, Any] | None:
        with self._session_factory() as session:
            row = session.scalar(
                select(ExecutionEnvironmentImage).where(
                    ExecutionEnvironmentImage.environment_id == _uuid(environment_id),
                    ExecutionEnvironmentImage.dependency_hash == dependency_hash,
                )
            )
            if row is None:
                return None
            return {
                "id": str(row.id),
                "image_tag": row.image_tag,
                "image_digest": row.image_digest,
                "dependency_hash": row.dependency_hash,
            }

    def save_cached_image(self, data: dict[str, Any]) -> None:
        with self._session_factory() as session:
            with session.begin():
                existing = session.scalar(
                    select(ExecutionEnvironmentImage).where(
                        ExecutionEnvironmentImage.environment_id == _uuid(data["environment_id"]),
                        ExecutionEnvironmentImage.dependency_hash == data["dependency_hash"],
                    )
                )
                if existing is None:
                    session.add(
                        ExecutionEnvironmentImage(
                            owner_id=data["owner_id"],
                            environment_id=_uuid(data["environment_id"]),
                            framework=data["framework"],
                            base_image=data["base_image"],
                            dependency_hash=data["dependency_hash"],
                            image_tag=data["image_tag"],
                            image_digest=data.get("image_digest") or "",
                            dependency_lock=list(data.get("dependency_lock") or []),
                        )
                    )
