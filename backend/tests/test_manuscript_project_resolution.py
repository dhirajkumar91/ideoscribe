"""Regression tests for canonical external_id/UUID project resolution and ownership isolation in manuscripts."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

@compiles(PG_UUID, "sqlite")
def _compile_pg_uuid_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "CHAR(36)"


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


from adapters.persistence.postgres_manuscript import PostgresManuscriptRepository
from api.schemas.manuscript import ManuscriptCreateInput
from auth.dependencies import DEV_USER
from database.models.manuscript import (
    ManuscriptArtifact,
    ManuscriptCitation,
    ManuscriptClaim,
    ManuscriptExport,
    ManuscriptSection,
    ManuscriptVersion,
    ResearchManuscript,
)
from database.models.research_workspace import ResearchProject
from research_core.exceptions import AnalysisNotFoundError
from research_core.ownership import OwnershipContext, OwnershipViolationError
from research_core.services.manuscript.manuscript_registry import ManuscriptRegistry


def _sqlite_session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _record: Any) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    for tbl in (
        ResearchProject.__table__,
        ResearchManuscript.__table__,
        ManuscriptSection.__table__,
        ManuscriptVersion.__table__,
        ManuscriptClaim.__table__,
        ManuscriptCitation.__table__,
        ManuscriptArtifact.__table__,
        ManuscriptExport.__table__,
    ):
        tbl.create(bind=engine, checkfirst=True)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _seed_shared_external_id_projects(factory):
    ext_id = "f982a4e1-4214-4b89-b626-1141ec9a381e"
    dev_owner = DEV_USER["id"]
    other_owner = "480fc569-5074-44fe-be2d-ee1566e6719c"
    dev_pid = uuid.UUID("bf754b17-393a-4128-920c-2e48f5e4eb04")
    other_pid = uuid.UUID("acb1bb83-3a87-49f0-96d0-ea4b34b1b4e3")

    with factory() as s, s.begin():
        s.add(ResearchProject(id=dev_pid, external_id=ext_id, owner_id=dev_owner, name="test dysarthria speech"))
        s.add(ResearchProject(id=other_pid, external_id=ext_id, owner_id=other_owner, name="test dysarthria speech"))
    return ext_id, dev_owner, other_owner, str(dev_pid), str(other_pid)


def test_manuscript_create_and_list_resolve_external_id_to_canonical_uuid_with_owner_isolation() -> None:
    factory = _sqlite_session_factory()
    ext_id, dev_owner, other_owner, dev_pid, other_pid = _seed_shared_external_id_projects(factory)
    repo = PostgresManuscriptRepository(session_factory=factory)
    reg = ManuscriptRegistry(repo)

    ms = reg.create_manuscript(
        owner_id=dev_owner,
        project_id=ext_id,
        payload=ManuscriptCreateInput(title="Speaker-Independent Dysarthria Paper"),
    )
    # Persisted project_id MUST be canonical internal UUID, not raw external_id
    assert ms["project_id"] == dev_pid
    assert ms["owner_id"] == dev_owner

    # Retrievable via BOTH external_id and internal UUID for the owner
    by_ext = repo.list_manuscripts(dev_owner, ext_id)
    by_uuid = repo.list_manuscripts(dev_owner, dev_pid)
    assert [m["id"] for m in by_ext] == [ms["id"]]
    assert [m["id"] for m in by_uuid] == [ms["id"]]

    # Other owner sharing the SAME external_id MUST NOT see dev_owner's manuscript
    assert repo.list_manuscripts(other_owner, ext_id) == []
    assert repo.list_manuscripts(other_owner, dev_pid) == []

    # Creating under other_owner using external_id strictly targets other_pid
    other_ms = reg.create_manuscript(
        owner_id=other_owner,
        project_id=ext_id,
        payload=ManuscriptCreateInput(title="Other User Paper"),
    )
    assert other_ms["project_id"] == other_pid
    assert other_ms["owner_id"] == other_owner
    assert [m["id"] for m in repo.list_manuscripts(dev_owner, ext_id)] == [ms["id"]]


def test_manuscript_create_rejects_nonexistent_and_other_users_project() -> None:
    factory = _sqlite_session_factory()
    _ext_id, dev_owner, _other_owner, _dev_pid, other_pid = _seed_shared_external_id_projects(factory)
    repo = PostgresManuscriptRepository(session_factory=factory)
    reg = ManuscriptRegistry(repo)

    with pytest.raises(AnalysisNotFoundError, match="not found for owner"):
        reg.create_manuscript(
            owner_id=dev_owner,
            project_id=str(uuid.uuid4()),
            payload=ManuscriptCreateInput(title="Ghost Project"),
        )

    with pytest.raises(AnalysisNotFoundError, match="not found for owner"):
        reg.create_manuscript(
            owner_id=dev_owner,
            project_id=other_pid,
            payload=ManuscriptCreateInput(title="Cross-Owner Attempt"),
        )


def test_evidence_aggregator_preserves_explicit_ownership_context_rejection() -> None:
    factory = _sqlite_session_factory()
    ext_id, dev_owner, _other_owner, _dev_pid, other_pid = _seed_shared_external_id_projects(factory)
    repo = PostgresManuscriptRepository(session_factory=factory)
    reg = ManuscriptRegistry(repo)

    wrong_ctx = OwnershipContext(owner_id=dev_owner, project_id=other_pid, scope="project")
    with pytest.raises(OwnershipViolationError):
        reg.evidence.aggregate_project_evidence(
            owner_id=dev_owner,
            project_id=ext_id,
            ownership_context=wrong_ctx,
        )
