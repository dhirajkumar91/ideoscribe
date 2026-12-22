"""Tests for project-scoped and general multi-model token usage aggregation and API."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

import api.routes.orchestration as orch_routes
import auth.dependencies as auth_deps
from adapters.persistence.postgres_orchestration import PostgresOrchestrationRepository
from database.models.multi_agent import AgentProviderUsage, AgentTask
from database.models.research_workspace import (
    ResearchChatMessage,
    ResearchConversation,
    ResearchProject,
)
from main import app
from research_core.exceptions import AnalysisNotFoundError
from research_core.ownership import OwnershipViolationError


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_type, _compiler, **_kw):
    return "JSON"


def _make_session_factory(tmp_path):
    db_file = tmp_path / "token_usage_test.sqlite"
    engine = create_engine(
        f"sqlite+pysqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _fk(conn, _rec):
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def _strip_pg_casts(conn, cursor, statement, parameters, context, executemany):
        if "CREATE TABLE" in statement and "::jsonb" in statement:
            statement = statement.replace("::jsonb", "")
        return statement, parameters

    for tbl in (
        ResearchProject.__table__,
        ResearchConversation.__table__,
        ResearchChatMessage.__table__,
        AgentTask.__table__,
        AgentProviderUsage.__table__,
    ):
        tbl.create(bind=engine, checkfirst=True)

    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def test_scoped_aggregation_dedup_partial_and_isolation(tmp_path):
    SessionFactory = _make_session_factory(tmp_path)
    repo = PostgresOrchestrationRepository(session_factory=SessionFactory)

    owner_a = "owner-a"
    owner_b = "owner-b"

    with SessionFactory.begin() as s:
        proj_a = ResearchProject(
            id=uuid.uuid4(),
            owner_id=owner_a,
            external_id="local-proj-a",
            name="Project A",
            description="",
        )
        proj_a_other = ResearchProject(
            id=uuid.uuid4(),
            owner_id=owner_a,
            external_id="local-proj-a2",
            name="Project A2",
            description="",
        )
        proj_b = ResearchProject(
            id=uuid.uuid4(),
            owner_id=owner_b,
            external_id="local-proj-a",  # same external_id for another user
            name="Project B",
            description="",
        )
        s.add_all([proj_a, proj_a_other, proj_b])
        s.flush()

        # Tasks in Project A, Project A2, Project B, and General (project_id=None)
        task_a_groq = AgentTask(
            id=uuid.uuid4(),
            correlation_id="corr-a1",
            owner_id=owner_a,
            project_id=proj_a.id,
            intent="gap_analysis",
            domain="research_chat",
            status="completed",
        )
        task_a_gemini = AgentTask(
            id=uuid.uuid4(),
            correlation_id="corr-a2",
            owner_id=owner_a,
            project_id=proj_a.id,
            intent="paper_analysis",
            domain="research_chat",
            status="completed",
        )
        task_a2 = AgentTask(
            id=uuid.uuid4(),
            correlation_id="corr-a2-other",
            owner_id=owner_a,
            project_id=proj_a_other.id,
            intent="comparison",
            domain="research_chat",
            status="completed",
        )
        task_gen = AgentTask(
            id=uuid.uuid4(),
            correlation_id="corr-gen",
            owner_id=owner_a,
            project_id=None,
            intent="web_research",
            domain="research_chat",
            status="completed",
        )
        task_b = AgentTask(
            id=uuid.uuid4(),
            correlation_id="corr-b1",
            owner_id=owner_b,
            project_id=proj_b.id,
            intent="gap_analysis",
            domain="research_chat",
            status="completed",
        )
        s.add_all([task_a_groq, task_a_gemini, task_a2, task_gen, task_b])
        s.flush()

        # Provider telemetry rows
        s.add_all(
            [
                AgentProviderUsage(
                    task_id=task_a_groq.id,
                    owner_id=owner_a,
                    role="research_supervisor",
                    provider="groq",
                    model="qwen/qwen3.8-27b",
                    prompt_tokens=5200,
                    completion_tokens=3100,
                    total_tokens=8300,
                    status="succeeded",
                ),
                # Failed retry on SambaNova inside Project A
                AgentProviderUsage(
                    task_id=task_a_groq.id,
                    owner_id=owner_a,
                    role="gap_researcher",
                    provider="sambanova",
                    model="gpt-oss-120b",
                    prompt_tokens=0,
                    completion_tokens=0,
                    total_tokens=0,
                    status="failed",
                    error_category="rate_limited",
                ),
                # Succeeded Gemini call in Project A where provider did NOT report usage (0, 0, 0 without message usage)
                AgentProviderUsage(
                    task_id=task_a_gemini.id,
                    owner_id=owner_a,
                    role="paper_analyst",
                    provider="gemini",
                    model="gemini-3.8-flash",
                    prompt_tokens=0,
                    completion_tokens=0,
                    total_tokens=0,
                    status="succeeded",
                ),
                # Unrelated project (Project A2) should not pollute Project A
                AgentProviderUsage(
                    task_id=task_a2.id,
                    owner_id=owner_a,
                    role="cross_paper_analyst",
                    provider="groq",
                    model="openai/gpt-oss-120b",
                    prompt_tokens=9999,
                    completion_tokens=1111,
                    total_tokens=11110,
                    status="succeeded",
                ),
                # General task for owner_a
                AgentProviderUsage(
                    task_id=task_gen.id,
                    owner_id=owner_a,
                    role="research_supervisor",
                    provider="groq",
                    model="qwen/qwen3.8-27b",
                    prompt_tokens=1000,
                    completion_tokens=500,
                    total_tokens=1500,
                    status="succeeded",
                ),
                # Unrelated user B
                AgentProviderUsage(
                    task_id=task_b.id,
                    owner_id=owner_b,
                    role="research_supervisor",
                    provider="openrouter",
                    model="z-ai/glm-5.3:free",
                    prompt_tokens=7777,
                    completion_tokens=2222,
                    total_tokens=9999,
                    status="succeeded",
                ),
            ]
        )

        # Conversations + messages:
        # 1) Duplicate task_id message in Project A (MUST NOT be double counted!)
        # 2) DirectChatService message without task_id in Project A (MUST be counted!)
        # 3) Deterministic instant greeting in Project A (MUST be ignored!)
        # 4) DirectChatService message in General conversation for owner_a
        conv_proj_a = ResearchConversation(
            id=uuid.uuid4(),
            project_id=proj_a.id,
            owner_id=owner_a,
            scope="project",
            selected_paper_ids=[],
            title="Project Chat",
        )
        conv_gen_a = ResearchConversation(
            id=uuid.uuid4(),
            project_id=None,
            owner_id=owner_a,
            scope="general",
            selected_paper_ids=[],
            title="General Chat",
        )
        s.add_all([conv_proj_a, conv_gen_a])
        s.flush()

        s.add_all(
            [
                ResearchChatMessage(
                    conversation_id=conv_proj_a.id,
                    role="assistant",
                    content="Orchestrated answer",
                    status="completed",
                    metadata_json={
                        "task_id": str(task_a_groq.id),
                        "selected_provider": "groq",
                        "selected_model": "qwen/qwen3.8-27b",
                        "token_usage": {"input_tokens": 5200, "output_tokens": 3100, "total_tokens": 8300},
                    },
                ),
                ResearchChatMessage(
                    conversation_id=conv_proj_a.id,
                    role="assistant",
                    content="Direct LLM answer",
                    status="completed",
                    metadata_json={
                        "route": "direct_llm",
                        "selected_provider": "groq",
                        "selected_model": "qwen/qwen3.8-27b",
                        "token_usage": {"input_tokens": 400, "output_tokens": 200, "total_tokens": 600},
                    },
                ),
                ResearchChatMessage(
                    conversation_id=conv_proj_a.id,
                    role="assistant",
                    content="Hello!",
                    status="completed",
                    metadata_json={
                        "route": "instant",
                        "selected_provider": "deterministic",
                        "selected_model": "instant",
                    },
                ),
                ResearchChatMessage(
                    conversation_id=conv_gen_a.id,
                    role="assistant",
                    content="General direct reply",
                    status="completed",
                    metadata_json={
                        "route": "direct_llm",
                        "selected_provider": "openrouter",
                        "selected_model": "prime-intellect/intellect-4:free",
                        "token_usage": {"input_tokens": 300, "output_tokens": 120, "total_tokens": 420},
                    },
                ),
            ]
        )

    # Resolve by external_id works identically to UUID
    proj_summary = repo.summarize_provider_usage(owner_id=owner_a, project_id="local-proj-a")
    assert proj_summary["scope"] == "project"
    assert proj_summary["project_id"] == str(proj_a.id)
    # 5200 (task_a_groq) + 400 (direct) = 5600 — NO double count of 5200!
    assert proj_summary["input_tokens"] == 5600
    assert proj_summary["output_tokens"] == 3300
    assert proj_summary["total_tokens"] == 8900
    assert proj_summary["requests"] == 4  # 1 groq task + 1 groq direct + 1 sambanova failed + 1 gemini no-usage
    assert proj_summary["succeeded_requests"] == 3
    assert proj_summary["failed_requests"] == 1
    assert proj_summary["usage_complete"] is False  # Gemini succeeded call had missing usage!

    by_key = {(m["provider"], m["model"]): m for m in proj_summary["models"]}
    assert set(by_key.keys()) == {
        ("groq", "qwen/qwen3.8-27b"),
        ("sambanova", "gpt-oss-120b"),
        ("gemini", "gemini-3.8-flash"),
    }
    # Unused Project A2 model and Owner B model are absent
    assert ("groq", "openai/gpt-oss-120b") not in by_key
    assert ("openrouter", "z-ai/glm-5.3:free") not in by_key

    assert by_key[("groq", "qwen/qwen3.8-27b")]["input_tokens"] == 5600
    assert by_key[("groq", "qwen/qwen3.8-27b")]["requests"] == 2
    assert by_key[("gemini", "gemini-3.8-flash")]["usage_available"] is False
    assert by_key[("gemini", "gemini-3.8-flash")]["input_tokens"] is None
    assert by_key[("sambanova", "gpt-oss-120b")]["failed_requests"] == 1
    assert by_key[("sambanova", "gpt-oss-120b")]["input_tokens"] == 0

    # General scope excludes all project usage and other users
    gen_summary = repo.summarize_provider_usage(owner_id=owner_a, scope="general")
    assert gen_summary["scope"] == "general"
    assert gen_summary["project_id"] is None
    assert gen_summary["input_tokens"] == 1300  # 1000 + 300
    assert gen_summary["output_tokens"] == 620  # 500 + 120
    assert gen_summary["total_tokens"] == 1920
    assert gen_summary["usage_complete"] is True
    assert {(m["provider"], m["model"]) for m in gen_summary["models"]} == {
        ("groq", "qwen/qwen3.8-27b"),
        ("openrouter", "prime-intellect/intellect-4:free"),
    }

    # Foreign owner accessing proj_a UUID gets OwnershipViolationError (403); unknown gets 404
    with pytest.raises(OwnershipViolationError):
        repo.summarize_provider_usage(owner_id=owner_b, project_id=str(proj_a.id))
    with pytest.raises(AnalysisNotFoundError):
        repo.summarize_provider_usage(owner_id=owner_a, project_id="does-not-exist")


def test_usage_endpoint_returns_scoped_summary_and_enforces_ownership(tmp_path, monkeypatch: pytest.MonkeyPatch):
    SessionFactory = _make_session_factory(tmp_path)
    repo = PostgresOrchestrationRepository(session_factory=SessionFactory)

    with SessionFactory.begin() as s:
        proj = ResearchProject(
            id=uuid.uuid4(),
            owner_id="user-1",
            external_id="proj-ext-1",
            name="Scoped Project",
            description="",
        )
        s.add(proj)
        s.flush()
        task = AgentTask(
            id=uuid.uuid4(),
            correlation_id="c-1",
            owner_id="user-1",
            project_id=proj.id,
            intent="paper_analysis",
            domain="research_chat",
            status="completed",
        )
        s.add(task)
        s.flush()
        s.add(
            AgentProviderUsage(
                task_id=task.id,
                owner_id="user-1",
                role="paper_analyst",
                provider="groq",
                model="qwen/qwen3.8-27b",
                prompt_tokens=2100,
                completion_tokens=900,
                total_tokens=3000,
                status="succeeded",
            )
        )

    monkeypatch.setattr(orch_routes, "_repo", lambda: repo)
    current_user = {"id": "user-1", "email": "u1@x.io", "full_name": "U1", "role": "user", "is_active": True}
    app.dependency_overrides[auth_deps.get_current_user] = lambda: current_user
    try:
        client = TestClient(app)

        ok = client.get("/api/v1/agents/providers/usage?project_id=proj-ext-1")
        assert ok.status_code == 200
        body = ok.json()
        assert body["scope"] == "project"
        assert body["total_tokens"] == 3000
        assert body["models"][0]["model"] == "qwen/qwen3.8-27b"
        assert "quota" in body and "usage" in body

        empty_gen = client.get("/api/v1/agents/providers/usage?scope=general")
        assert empty_gen.status_code == 200
        assert empty_gen.json()["models"] == []
        assert empty_gen.json()["total_tokens"] == 0

        # Switch authenticated user -> 403 on user-1's UUID
        current_user = {"id": "user-2", "email": "u2@x.io", "full_name": "U2", "role": "user", "is_active": True}
        forbidden = client.get(f"/api/v1/agents/providers/usage?project_id={proj.id}")
        assert forbidden.status_code == 403
    finally:
        app.dependency_overrides.clear()
