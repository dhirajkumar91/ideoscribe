"""Owner-scoped repository for ResearchEnvironment metadata."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from database.models.research_environment import ResearchEnvironment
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


def _environment_payload(row: ResearchEnvironment) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id) if row.project_id else None,
        "environment_name": row.environment_name,
        "operating_system": row.operating_system,
        "python_executable": row.python_executable,
        "python_version": row.python_version,
        "framework": row.framework,
        "framework_version": row.framework_version,
        "compute_provider": row.compute_provider,
        "device_type": row.device_type,
        "storage_config": row.storage_config or {},
        "environment_config": row.environment_config or {},
        "validation_status": row.validation_status,
        "validation_report": row.validation_report or {},
        "is_active": bool(row.is_active),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class PostgresEnvironmentRepository:
    def __init__(self, session_factory: Callable[[], Session] | None = None) -> None:
        self._session_factory = session_factory or SessionLocal

    def resolve_project(self, owner_id: str, project_id_or_external: str) -> dict[str, Any] | None:
        with self._session_factory() as session:
            candidate_uuid = _maybe_uuid(project_id_or_external)
            if candidate_uuid is not None:
                stmt = select(ResearchProject).where(
                    ResearchProject.owner_id == owner_id,
                    or_(
                        ResearchProject.id == candidate_uuid,
                        ResearchProject.external_id == project_id_or_external,
                    ),
                )
            else:
                stmt = select(ResearchProject).where(
                    ResearchProject.owner_id == owner_id,
                    ResearchProject.external_id == project_id_or_external,
                )
            row = session.scalar(stmt)
            if row is None:
                return None
            return {"id": str(row.id), "owner_id": row.owner_id, "external_id": row.external_id, "name": row.name}

    def list_other_project_storage_roots(
        self,
        owner_id: str,
        *,
        exclude_project_id: str | None = None,
    ) -> list[str]:
        with self._session_factory() as session:
            stmt = select(ResearchEnvironment).where(
                ResearchEnvironment.owner_id == owner_id,
                ResearchEnvironment.is_active.is_(True),
            )
            if exclude_project_id:
                ex_uuid = _maybe_uuid(exclude_project_id)
                if ex_uuid is not None:
                    stmt = stmt.where(
                        or_(
                            ResearchEnvironment.project_id.is_(None),
                            ResearchEnvironment.project_id != ex_uuid,
                        )
                    )
            rows = session.scalars(stmt).all()
            roots: list[str] = []
            for row in rows:
                if row.project_id is None and exclude_project_id is None:
                    continue
                if exclude_project_id and str(row.project_id) == str(exclude_project_id):
                    continue
                storage = row.storage_config or {}
                for key in ("project_storage", "dataset_storage", "checkpoints"):
                    val = storage.get(key)
                    if isinstance(val, str) and val.strip():
                        roots.append(val)
            return roots

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = ResearchEnvironment(
                    owner_id=data["owner_id"],
                    project_id=_maybe_uuid(data.get("project_id")),
                    environment_name=data["environment_name"],
                    operating_system=data["operating_system"],
                    python_executable=data["python_executable"],
                    python_version=data["python_version"],
                    framework=data["framework"],
                    framework_version=data.get("framework_version"),
                    compute_provider=data["compute_provider"],
                    device_type=data["device_type"],
                    storage_config=dict(data.get("storage_config") or {}),
                    environment_config=dict(data.get("environment_config") or {}),
                    validation_status=data["validation_status"],
                    validation_report=dict(data.get("validation_report") or {}),
                    is_active=bool(data.get("is_active", True)),
                )
                session.add(row)
                session.flush()
                return _environment_payload(row)

    def get(self, owner_id: str, environment_id: str) -> dict[str, Any] | None:
        env_uuid = _maybe_uuid(environment_id)
        if env_uuid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ResearchEnvironment).where(
                    ResearchEnvironment.owner_id == owner_id,
                    ResearchEnvironment.id == env_uuid,
                )
            )
            return _environment_payload(row) if row else None

    def list(
        self,
        owner_id: str,
        *,
        project_id: str | None = None,
        include_inactive: bool = False,
    ) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            stmt = select(ResearchEnvironment).where(ResearchEnvironment.owner_id == owner_id)
            if project_id is not None:
                p_uuid = _maybe_uuid(project_id)
                if p_uuid is None:
                    return []
                stmt = stmt.where(ResearchEnvironment.project_id == p_uuid)
            if not include_inactive:
                stmt = stmt.where(ResearchEnvironment.is_active.is_(True))
            rows = session.scalars(stmt.order_by(desc(ResearchEnvironment.updated_at))).all()
            return [_environment_payload(row) for row in rows]

    def update(self, owner_id: str, environment_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
        env_uuid = _maybe_uuid(environment_id)
        if env_uuid is None:
            return None
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ResearchEnvironment).where(
                        ResearchEnvironment.owner_id == owner_id,
                        ResearchEnvironment.id == env_uuid,
                    )
                )
                if row is None:
                    return None
                for attr in (
                    "environment_name",
                    "operating_system",
                    "python_executable",
                    "python_version",
                    "framework",
                    "framework_version",
                    "compute_provider",
                    "device_type",
                    "storage_config",
                    "environment_config",
                    "validation_status",
                    "validation_report",
                    "is_active",
                ):
                    if attr in changes:
                        setattr(row, attr, changes[attr])
                row.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _environment_payload(row)
