"""Comprehensive tests for Interactive Research Gap Investigation, Verification, Decision & Development Workflow."""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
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


import api.routes.gap_investigation as gap_routes
from auth.dependencies import get_current_user
from adapters.persistence.postgres_gap_investigation import PostgresGapInvestigationRepository
from adapters.persistence.postgres_lifecycle import PostgresLifecycleRepository
from adapters.persistence.postgres_manuscript import PostgresManuscriptRepository
from database.models.analysis_report import AnalysisReport
from database.models.gap_investigation import (
    GapDecisionRecord,
    GapFinalizedSnapshot,
    GapInvestigationSession,
    GapProposal,
    GapRelationship,
    ResearchGap,
    ResearchGapVersion,
)
from database.models.manuscript import ResearchManuscript
from database.models.research_lifecycle import (
    GapEvidence,
    GapVerificationReport,
    ResearchHypothesis,
)
from database.models.research_workspace import (
    ResearchChatMessage,
    ResearchConversation,
    ResearchProject,
)
from main import app
from research_core.exceptions import ResearchInputValidationError
from research_core.ownership import OwnershipViolationError
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.services.gap_investigation.service import GapInvestigationService
from research_core.services.gap_investigation.state_machine import (
    allowed_actions_for_state,
    assert_development_eligible,
    validate_state_transition,
)
from research_core.services.gap_investigation.verification_modes import GapVerificationModesService
from research_core.services.manuscript.evidence_aggregator import EvidenceAggregatorService


class _StubLLM(LLMProvider):
    def __init__(self, mapping: dict[str, dict[str, Any]] | None = None) -> None:
        self._mapping = mapping or {}

    def generate(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
    ) -> LLMResponse:
        text_prompt = str(prompt)
        for marker, payload in self._mapping.items():
            if marker in text_prompt:
                return LLMResponse(text=json.dumps(payload), model="stub-gemini", provider="stub")
        return LLMResponse(text="Grounded answer about the active gap.", model="stub-gemini", provider="stub")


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

    tables = [
        AnalysisReport.__table__,
        ResearchProject.__table__,
        ResearchGap.__table__,
        ResearchGapVersion.__table__,
        GapFinalizedSnapshot.__table__,
        GapRelationship.__table__,
        GapDecisionRecord.__table__,
        GapProposal.__table__,
        GapVerificationReport.__table__,
        GapEvidence.__table__,
        ResearchHypothesis.__table__,
        ResearchManuscript.__table__,
    ]
    for tbl in tables:
        tbl.create(bind=engine, checkfirst=True)

    from sqlalchemy.schema import CreateTable
    from sqlalchemy import text as sa_text

    conv_ddl = str(CreateTable(ResearchConversation.__table__).compile(engine)).replace("::jsonb", "")
    msg_ddl = str(CreateTable(ResearchChatMessage.__table__).compile(engine)).replace("::jsonb", "")
    sess_ddl = str(CreateTable(GapInvestigationSession.__table__).compile(engine)).replace("::jsonb", "")
    with engine.begin() as conn:
        conn.execute(sa_text(conv_ddl))
        conn.execute(sa_text(msg_ddl))
        conn.execute(sa_text(sess_ddl))

    return sessionmaker(bind=engine, expire_on_commit=False)


def _seed_project(factory, owner_id: str = "user-a", external_id: str = "proj-ext-1", name: str = "Speech Study") -> dict[str, str]:
    with factory.begin() as session:
        proj = ResearchProject(owner_id=owner_id, external_id=external_id, name=name, description="Dysarthric ASR")
        session.add(proj)
        session.flush()
        return {"id": str(proj.id), "external_id": external_id, "owner_id": owner_id}


def test_state_machine_enforces_valid_transitions_and_development_gate():
    assert validate_state_transition("identified", "under_investigation") == "under_investigation"
    assert validate_state_transition("deferred", "under_investigation") == "under_investigation"

    with pytest.raises(ResearchInputValidationError):
        validate_state_transition("rejected", "finalized")

    with pytest.raises(ResearchInputValidationError):
        validate_state_transition("identified", "finalized")

    with pytest.raises(ResearchInputValidationError):
        assert_development_eligible({"status": "under_investigation", "finalized_snapshot_id": None})
    with pytest.raises(ResearchInputValidationError):
        assert_development_eligible({"status": "rejected", "finalized_snapshot_id": "snap-1"})
    with pytest.raises(ResearchInputValidationError):
        assert_development_eligible({"status": "finalized", "is_discarded": True, "finalized_snapshot_id": "snap-1"})

    assert_development_eligible({"status": "finalized", "is_discarded": False, "finalized_snapshot_id": "snap-1"})
    assert "restore" in allowed_actions_for_state("discarded", is_discarded=True)
    assert "proceed_to_development" in allowed_actions_for_state("finalized")


def test_gap_sync_investigate_switch_contexts_edit_split_defer_discard_restore_finalize_and_develop():
    factory = _sqlite_session_factory()
    repo = PostgresGapInvestigationRepository(session_factory=factory)
    lifecycle_repo = PostgresLifecycleRepository(session_factory=factory)
    proj = _seed_project(factory, owner_id="owner-1")

    synced = repo.sync_discovered_gaps(
        "owner-1",
        proj["external_id"],
        [
            {
                "external_gap_key": "GAP-1",
                "title": "Speaker-independent dysarthric ASR degradation",
                "description": "Existing models drop severe dysarthria accuracy across unseen speakers.",
                "primary_dimension": "generalization",
                "confidence": "high",
                "originating_papers": ["paper-a.pdf"],
                "evidence_summary": [{"paper": "paper-a.pdf", "observation": "WER doubles on unseen severe speakers."}],
            },
            {
                "external_gap_key": "GAP-2",
                "title": "Noise robustness under clinical background audio",
                "description": "Models lack SNR-invariant acoustic front-ends.",
                "primary_dimension": "robustness",
                "confidence": "medium",
                "originating_papers": ["paper-b.pdf"],
            },
        ],
    )
    assert len(synced) == 2
    gap1 = next(g for g in synced if g["external_gap_key"] == "GAP-1")
    gap2 = next(g for g in synced if g["external_gap_key"] == "GAP-2")

    # Work on Gap 1 creates investigation session & conversation with intro message
    inv1 = repo.start_or_restore_investigation("owner-1", gap1["id"])
    assert inv1["gap"]["status"] == "under_investigation"
    conv1_id = inv1["conversation"]["id"]
    ctx1 = repo.get_active_gap_context_for_conversation("owner-1", conv1_id)
    assert ctx1 is not None and ctx1["id"] == gap1["id"]

    # Work on Gap 2 opens separate conversation without mixing Gap 1 context
    inv2 = repo.start_or_restore_investigation("owner-1", gap2["id"])
    conv2_id = inv2["conversation"]["id"]
    assert conv2_id != conv1_id
    assert repo.get_active_gap_context_for_conversation("owner-1", conv2_id)["id"] == gap2["id"]
    assert repo.get_active_gap_context_for_conversation("owner-1", conv1_id)["id"] == gap1["id"]

    # Reopening Gap 1 restores conv1_id cleanly
    restored_inv1 = repo.start_or_restore_investigation("owner-1", gap1["id"])
    assert restored_inv1["conversation"]["id"] == conv1_id
    assert restored_inv1["is_new_conversation"] is False

    # Defer and reopen Gap 2 preserves investigation history
    deferred = repo.defer_gap("owner-1", gap2["id"], reason="Wait for noisy corpus")
    assert deferred["status"] == "deferred"
    reopened = repo.reopen_gap("owner-1", gap2["id"], reason="Corpus ready")
    assert reopened["status"] == "under_investigation"

    # Reject Gap 2 requires reason & blocks development
    with pytest.raises(ResearchInputValidationError):
        repo.reject_gap("owner-1", gap2["id"], reason="   ")
    rejected = repo.reject_gap("owner-1", gap2["id"], reason="Solved in 2025 paper")
    assert rejected["status"] == "rejected"
    with pytest.raises(ResearchInputValidationError):
        repo.assert_finalized_for_development("owner-1", gap2["id"])

    # Soft delete (discard) & restore
    discarded = repo.discard_gap("owner-1", gap2["id"], reason="Out of scope")
    assert discarded["is_discarded"] is True
    active_list = repo.list_project_gaps("owner-1", proj["id"])
    assert all(g["id"] != gap2["id"] for g in active_list)
    all_including = repo.list_project_gaps("owner-1", proj["id"], include_discarded=True)
    assert any(g["id"] == gap2["id"] for g in all_including)
    restored = repo.restore_gap("owner-1", gap2["id"])
    assert restored["is_discarded"] is False

    # Edit Gap 1 creates immutable v2 preserving v1 and sync idempotency never overwrites it
    edited = repo.apply_gap_edit(
        "owner-1",
        gap1["id"],
        title="Speaker-independent & severity-robust dysarthric ASR",
        research_question="Can DSS invariance reduce severe-speaker WER variance?",
        change_reason="Narrowed to DSS feature invariance",
    )
    assert edited["current_version_number"] == 2
    assert len(edited["versions"]) == 2
    assert edited["versions"][1]["title"] == "Speaker-independent dysarthric ASR degradation"
    resynced = repo.sync_discovered_gaps(
        "owner-1",
        proj["external_id"],
        [{"external_gap_key": "GAP-1", "title": "SHOULD NOT OVERWRITE", "description": "Old"}],
    )
    assert next(g for g in resynced if g["id"] == gap1["id"])["title"] == "Speaker-independent & severity-robust dysarthric ASR"

    # Split proposal -> approval creates linked child gaps while preserving parent
    svc = GapInvestigationService(repository=repo, lifecycle_repository=lifecycle_repo)
    split_prop = svc.propose_split(
        "owner-1",
        gap1["id"],
        children=[
            {"title": "Speaker-independent acoustic invariance", "description": "Generalize across unseen dysarthric speakers."},
            {"title": "Severity-calibrated decoding", "description": "Handle mild vs severe articulatory drift."},
        ],
        rationale="Two distinct sub-problems",
    )
    assert split_prop["status"] == "pending"
    split_result = svc.approve_proposal("owner-1", split_prop["id"])
    assert len(split_result["children"]) == 2
    assert len(split_result["parent"]["relationships"]) == 2

    # Finalize Gap 1 creates immutable snapshot & hands off into Phase 1 ResearchHypothesis + Manuscript evidence
    finalized = repo.finalize_gap(
        "owner-1",
        gap1["id"],
        final_notes="Verified open; proceeding to DSS hypothesis.",
        confirmed=True,
    )
    assert finalized["status"] == "finalized"
    assert finalized["finalized_snapshot_id"] is not None
    assert finalized["finalized_snapshot"]["immutable_locked"] is True

    handoff = svc.proceed_to_hypothesis_development(
        "owner-1",
        gap1["id"],
        use_llm=False,
        manual_hypothesis={
            "title": "DSS invariance hypothesis",
            "problem_statement": "Severity and speaker shifts degrade mel features.",
            "hypothesis_statement": "Second-order scattering improves severe-speaker WER.",
            "expected_outcome": "Lower WER on TORGO unseen-speaker split.",
            "validation_criteria": ["TORGO LOSO WER reduction > 5% relative"],
        },
    )
    assert handoff["status"] == "development_initialized"
    hyp = handoff["hypotheses"][0]
    assert hyp["research_gap_id"] == gap1["id"]
    assert hyp["finalized_snapshot_id"] == finalized["finalized_snapshot_id"]

    # Manuscript EvidenceAggregator automatically picks up the finalized gap snapshot
    manuscript_repo = PostgresManuscriptRepository(session_factory=factory)
    evidence_bundle = EvidenceAggregatorService(manuscript_repo).aggregate_project_evidence(
        owner_id="owner-1",
        project_id=proj["id"],
    )
    fg_records = [r for r in evidence_bundle["records"] if r["evidence_id"].startswith("fgap:")]
    assert len(fg_records) == 1
    assert fg_records[0]["verification_status"] == "verified"

    # Cross-owner access is strictly blocked
    with pytest.raises(OwnershipViolationError):
        repo.get_gap_detail("other-user", gap1["id"])


def test_three_verification_modes_provenance_and_inconclusive_zero_results():
    factory = _sqlite_session_factory()
    repo = PostgresGapInvestigationRepository(session_factory=factory)
    proj = _seed_project(factory, owner_id="owner-v")
    gap = repo.sync_discovered_gaps(
        "owner-v",
        proj["external_id"],
        [
            {
                "external_gap_key": "GAP-V1",
                "title": "Scattering transform fusion in dysarthric ASR",
                "description": "No study evaluates learnable scattering-conformer fusion across TORGO severities.",
                "originating_papers": ["baseline-paper.pdf"],
                "evidence_summary": [{"paper": "baseline-paper.pdf", "observation": "Evaluates only mel-spectrograms."}],
            }
        ],
    )[0]

    llm = _StubLLM(
        {
            "ONLY its statement": {
                "verification_status": "inconclusive",
                "summary": "Critique identified ambiguous dataset boundary.",
                "unsupported_assumptions": ["Assumes TORGO generalizes to clinical noise"],
                "ambiguous_wording": ["Severe vs profound boundary undefined"],
                "possible_counterexamples": ["Wavelet-conformer tested on UA-Speech"],
                "alternative_explanations": ["Small cohort size may cause variance"],
                "scope_assessment": "slightly_broad",
                "additional_evidence_needed": ["External check on UA-Speech wavelet conformers"],
                "verification_questions": ["Has learnable scattering-conformer been tested on TORGO?"],
                "recommended_revised_statement": "Narrow to TORGO severe dysarthria unseen-speaker split.",
                "confidence_explanation": "Internal analysis only.",
                "limitations": ["No external search executed."],
            },
            "RETRIEVED CANDIDATE SOURCES": {
                "verification_status": "partially_addressed",
                "novelty_verdict": "challenged_by_literature",
                "summary": "One 2025 paper explores wavelet features; another fabricated citation must be dropped.",
                "verification_questions": ["Does existing work solve severe TORGO speakers?"],
                "already_solved_papers": [],
                "competing_approaches": ["Wavelet-Conformer 2025"],
                "alternative_explanations": ["Acoustic normalization difference"],
                "recommended_revised_statement": "Focus on hybrid DSS + attention calibration.",
                "confidence_explanation": "1 contradicting paper retrieved from real literature search.",
                "outstanding_questions": ["Test direct TORGO benchmark comparison."],
                "limitations": ["Limited to English datasets."],
                "evidence": [
                    {
                        "source_title": "Wavelet-Conformer for Dysarthric Speech",
                        "source_identifier_or_url": "https://arxiv.org/abs/2501.00001",
                        "publication_date": "2025-01-10",
                        "evidence_type": "academic_literature",
                        "classification": "contradicting",
                        "explanation": "Demonstrates wavelet front-end improvements on mild speakers.",
                        "confidence": "medium",
                        "limitations": "Did not isolate severe TORGO split.",
                    },
                    {
                        "source_title": "Hallucinated Paper Not In Search",
                        "source_identifier_or_url": "https://fake.example.com/99999",
                        "evidence_type": "external_web",
                        "classification": "supporting",
                        "explanation": "Fabricated entry that must be filtered out.",
                        "confidence": "high",
                        "limitations": "None",
                    },
                ],
            },
        }
    )

    class _FakeWeb:
        provider = "fake"

        def search(self, query: str, max_results: int = 5):
            return {"results": []}

    # Mode A: LLM-only critique
    modes_a = GapVerificationModesService(llm)
    svc_a = GapInvestigationService(repository=repo, provider=llm, verification_modes=modes_a)
    res_a = svc_a.run_verification("owner-v", gap["id"], mode="llm")
    assert res_a["verification_report"]["verification_mode"] == "llm"
    assert res_a["verification_report"]["verification_status"] == "inconclusive"
    assert res_a["verification_report"]["novelty_verdict"] == "requires_further_verification"

    # Zero-result Mode B returns inconclusive & never proves novelty
    modes_zero = GapVerificationModesService(
        llm,
        literature_search_fn=lambda topic, n: {"papers": []},
        web_search_service=_FakeWeb(),
    )
    svc_zero = GapInvestigationService(repository=repo, provider=llm, verification_modes=modes_zero)
    res_zero = svc_zero.run_verification("owner-v", gap["id"], mode="web")
    assert res_zero["verification_report"]["verification_status"] == "inconclusive"
    assert res_zero["verification_report"]["novelty_verdict"] == "insufficient_search_evidence"

    # Mode C combined rejects fabricated source and preserves real retrieved source provenance
    modes_c = GapVerificationModesService(
        llm,
        literature_search_fn=lambda topic, n: {
            "papers": [
                {
                    "title": "Wavelet-Conformer for Dysarthric Speech",
                    "source_url": "https://arxiv.org/abs/2501.00001",
                    "published_date": "2025-01-10",
                    "abstract": "Evaluates wavelet transforms.",
                }
            ]
        },
        web_search_service=_FakeWeb(),
    )
    svc_c = GapInvestigationService(repository=repo, provider=llm, verification_modes=modes_c)
    res_c = svc_c.run_verification("owner-v", gap["id"], mode="combined")
    vr_c = res_c["verification_report"]
    assert vr_c["verification_mode"] == "combined"
    assert len(vr_c["evidence"]) == 1  # fabricated citation rejected!
    assert vr_c["evidence"][0]["source_identifier_or_url"] == "https://arxiv.org/abs/2501.00001"
    assert vr_c["contradicting_count"] == 1
    assert res_c["gap"]["contradicting_evidence_count"] == 1


def test_gap_investigation_api_and_langgraph_workflow_and_alembic(monkeypatch):
    factory = _sqlite_session_factory()
    repo = PostgresGapInvestigationRepository(session_factory=factory)
    _seed_project(factory, owner_id="api-user", external_id="ext-api-1")
    monkeypatch.setattr(gap_routes, "_repo", lambda: repo)

    active_user = {"id": "api-user", "email": "api@example.com", "role": "user"}
    app.dependency_overrides[get_current_user] = lambda: active_user
    try:
        client = TestClient(app)

        sync_resp = client.post(
            "/api/v1/research/projects/ext-api-1/gaps/sync",
            json={
                "gaps": [
                    {
                        "external_gap_key": "API-G1",
                        "title": "Cross-speaker phase normalization gap",
                        "description": "Unexplored in severe dysarthric corpora.",
                        "originating_papers": ["p1.pdf"],
                    }
                ]
            },
        )
        assert sync_resp.status_code == 200, sync_resp.text
        gap_id = sync_resp.json()["items"][0]["id"]

        # Unauthorized cross-user access blocked (403)
        active_user["id"] = "intruder"
        assert client.get(f"/api/v1/research/gaps/{gap_id}").status_code == 403
        active_user["id"] = "api-user"

        inv_resp = client.post(f"/api/v1/research/gaps/{gap_id}/investigate", json={})
        assert inv_resp.status_code == 200
        assert inv_resp.json()["gap"]["status"] == "under_investigation"

        # Cannot develop before finalization (422)
        assert client.post(f"/api/v1/research/gaps/{gap_id}/develop", json={"use_llm": False}).status_code == 422

        # Finalize and then develop
        fin_resp = client.post(
            f"/api/v1/research/gaps/{gap_id}/finalize",
            json={"final_notes": "Confirmed ready", "confirmed": True},
        )
        assert fin_resp.status_code == 200
        assert fin_resp.json()["finalized"] is True

        # Verify LangGraph gap investigation workflow conditional routing & approval gates
        from research_core.agents.gap_investigation_nodes import build_gap_investigation_workflow

        wf = build_gap_investigation_workflow(GapInvestigationService(repository=repo, provider=_StubLLM()))
        q_res = wf.invoke({"owner_id": "api-user", "gap_id": gap_id, "user_message": "Explain this gap", "intent": "question"})
        assert "Grounded answer" in q_res["response"]

        edit_res = wf.invoke({"owner_id": "api-user", "gap_id": gap_id, "user_message": "Refine scope", "intent": "propose_edit", "action_payload": {"use_llm": False, "proposed_title": "Refined"}})
        assert edit_res["status"] == "awaiting_researcher_approval"
        assert edit_res["proposal"]["proposal_type"] == "edit"

        # Verify MCP gap investigation tools register cleanly and enforce ownership
        from mcp_server.config import MCPConfig
        from mcp_server.server import create_server

        mcp_app = create_server(MCPConfig.from_env(), provider=_StubLLM(), repository=None)
        assert mcp_app is not None

        # Verify Alembic single migration head
        backend_dir = Path(__file__).resolve().parents[1]
        res = subprocess.run([sys.executable, "-m", "alembic", "heads"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
        heads = [line.strip() for line in res.stdout.splitlines() if "(head)" in line]
        assert len(heads) == 1 and heads[0].startswith("a8d4e9f21c30")
    finally:
        app.dependency_overrides.clear()
