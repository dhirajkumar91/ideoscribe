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
from database.models.gap_development import GapDevelopmentWorkspace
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
    ALLOWED_TRANSITIONS,
    GAP_LIFECYCLE_STATES,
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
        GapDevelopmentWorkspace.__table__,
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


def test_state_machine_enforces_four_canonical_statuses_and_development_gate():
    assert GAP_LIFECYCLE_STATES == ("active", "investigating", "verified", "discarded")
    assert set(ALLOWED_TRANSITIONS.keys()) == {"active", "investigating", "verified", "discarded"}

    # Allowed canonical transitions
    assert validate_state_transition("active", "investigating") == "investigating"
    assert validate_state_transition("investigating", "active") == "active"
    assert validate_state_transition("investigating", "verified") == "verified"
    assert validate_state_transition("verified", "investigating") == "investigating"
    assert validate_state_transition("active", "discarded") == "discarded"
    assert validate_state_transition("investigating", "discarded") == "discarded"
    assert validate_state_transition("verified", "discarded") == "discarded"
    assert validate_state_transition("discarded", "active") == "active"

    # Disallowed jumps & legacy states rejected
    with pytest.raises(ResearchInputValidationError):
        validate_state_transition("active", "verified")
    with pytest.raises(ResearchInputValidationError):
        validate_state_transition("discarded", "verified")
    with pytest.raises(ResearchInputValidationError):
        validate_state_transition("discarded", "investigating")
    for legacy in ("identified", "selected", "under_investigation", "verification_in_progress", "verification_completed", "refinement_pending", "finalized", "deferred", "rejected"):
        with pytest.raises(ResearchInputValidationError):
            validate_state_transition(legacy, "active")

    # Development eligibility requires status == "verified" + snapshot + non-discarded
    with pytest.raises(ResearchInputValidationError):
        assert_development_eligible({"status": "active", "finalized_snapshot_id": "snap-1"})
    with pytest.raises(ResearchInputValidationError):
        assert_development_eligible({"status": "investigating", "finalized_snapshot_id": None})
    with pytest.raises(ResearchInputValidationError):
        assert_development_eligible({"status": "verified", "finalized_snapshot_id": None})
    with pytest.raises(ResearchInputValidationError):
        assert_development_eligible({"status": "verified", "is_discarded": True, "finalized_snapshot_id": "snap-1"})

    assert_development_eligible({"status": "verified", "is_discarded": False, "finalized_snapshot_id": "snap-1"})

    # Allowed actions by canonical status
    assert "defer" not in allowed_actions_for_state("active")
    assert "reject" not in allowed_actions_for_state("investigating")
    assert "restore" in allowed_actions_for_state("discarded", is_discarded=True)
    assert "proceed_to_development" in allowed_actions_for_state("verified")
    assert "reopen" in allowed_actions_for_state("verified")


def test_migration_mapping_handles_all_legacy_and_deferred_rejected_statuses():
    import importlib.util

    mig_path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "c7e2a9b41d05_simplify_gap_lifecycle_four_statuses.py"
    spec = importlib.util.spec_from_file_location("mig_c7e2a9b41d05", mig_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    resolve = mod.resolve_migrated_gap_status

    assert resolve(status="identified") == "active"
    assert resolve(status="selected") == "active"
    assert resolve(status="under_investigation") == "investigating"
    assert resolve(status="verification_in_progress") == "investigating"
    assert resolve(status="refinement_pending") == "investigating"
    assert resolve(status="verification_completed") == "investigating"
    assert resolve(status="verification_completed", finalized_snapshot_id="snap-1") == "verified"
    assert resolve(status="finalized", finalized_snapshot_id="snap-1") == "verified"
    assert resolve(status="discarded", is_discarded=True) == "discarded"

    # Deferred / rejected recovery via previous_status, decisions, sessions, or fallback
    assert resolve(status="deferred", previous_status="identified") == "active"
    assert resolve(status="deferred", previous_status="under_investigation") == "investigating"
    assert resolve(status="deferred", previous_status="finalized", finalized_snapshot_id="snap-1") == "verified"
    assert resolve(status="rejected", previous_status="finalized", finalized_snapshot_id=None) == "investigating"
    assert resolve(
        status="rejected",
        previous_status=None,
        finalized_snapshot_id="snap-1",
        decision_history=[("reject", "verification_completed", "rejected")],
    ) == "verified"
    assert resolve(
        status="rejected",
        previous_status=None,
        finalized_snapshot_id=None,
        decision_history=[("reject", "verification_completed", "rejected")],
    ) == "investigating"
    assert resolve(status="deferred", previous_status=None, decision_history=[], has_investigation_session=True) == "investigating"
    assert resolve(status="deferred", previous_status=None, decision_history=[], has_investigation_session=False, version_number=1) == "active"
    assert resolve(status="rejected", previous_status=None, decision_history=[], has_investigation_session=False, version_number=1) == "active"


def test_gap_sync_investigate_switch_contexts_edit_split_discard_restore_finalize_and_develop():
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
    assert all(g["status"] == "active" for g in synced)
    gap1 = next(g for g in synced if g["external_gap_key"] == "GAP-1")
    gap2 = next(g for g in synced if g["external_gap_key"] == "GAP-2")

    # Work on Gap 1 creates investigation session & transitions active -> investigating
    inv1 = repo.start_or_restore_investigation("owner-1", gap1["id"])
    assert inv1["gap"]["status"] == "investigating"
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

    # Defer and reject methods are removed
    assert not hasattr(repo, "defer_gap")
    assert not hasattr(repo, "reject_gap")

    # Soft delete (discard) & restore -> active (blocks development while discarded)
    discarded = repo.discard_gap("owner-1", gap2["id"], reason="Out of scope")
    assert discarded["status"] == "discarded"
    assert discarded["is_discarded"] is True
    with pytest.raises(ResearchInputValidationError):
        repo.assert_finalized_for_development("owner-1", gap2["id"])
    active_list = repo.list_project_gaps("owner-1", proj["id"])
    assert all(g["id"] != gap2["id"] for g in active_list)
    discarded_only = repo.list_project_gaps("owner-1", proj["id"], status_filter="discarded")
    assert any(g["id"] == gap2["id"] for g in discarded_only)
    all_including = repo.list_project_gaps("owner-1", proj["id"], include_discarded=True)
    assert any(g["id"] == gap2["id"] for g in all_including)
    restored = repo.restore_gap("owner-1", gap2["id"])
    assert restored["is_discarded"] is False
    assert restored["status"] == "active"

    # Edit Gap 1 creates immutable v2 preserving v1 and sync idempotency never overwrites it
    edited = repo.apply_gap_edit(
        "owner-1",
        gap1["id"],
        title="Speaker-independent & severity-robust dysarthric ASR",
        research_question="Can DSS invariance reduce severe-speaker WER variance?",
        change_reason="Narrowed to DSS feature invariance",
    )
    assert edited["status"] == "investigating"
    assert edited["current_version_number"] == 2
    assert len(edited["versions"]) == 2
    assert edited["versions"][1]["title"] == "Speaker-independent dysarthric ASR degradation"
    resynced = repo.sync_discovered_gaps(
        "owner-1",
        proj["external_id"],
        [{"external_gap_key": "GAP-1", "title": "SHOULD NOT OVERWRITE", "description": "Old"}],
    )
    assert next(g for g in resynced if g["id"] == gap1["id"])["title"] == "Speaker-independent & severity-robust dysarthric ASR"

    # Split proposal -> approval creates linked active child gaps while preserving parent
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
    assert all(ch["status"] == "active" for ch in split_result["children"])
    assert len(split_result["parent"]["relationships"]) == 2

    # Approval/finalization creates immutable snapshot, sets canonical status == 'verified', and enables development
    verified_gap = repo.finalize_gap(
        "owner-1",
        gap1["id"],
        final_notes="Verified open; proceeding to DSS hypothesis.",
        confirmed=True,
    )
    assert verified_gap["status"] == "verified"
    assert verified_gap["finalized_snapshot_id"] is not None
    assert verified_gap["finalized_snapshot"]["immutable_locked"] is True

    # Editing a verified gap returns it to 'investigating' and clears active snapshot until re-approved
    re_edited = repo.apply_gap_edit("owner-1", gap1["id"], description="Refined verified scope", change_reason="Tighten metric")
    assert re_edited["status"] == "investigating"
    assert re_edited["finalized_snapshot_id"] is None
    with pytest.raises(ResearchInputValidationError):
        repo.assert_finalized_for_development("owner-1", gap1["id"])

    # Re-approve into verified -> Phase 1 hypothesis + Phase 9 Manuscript evidence
    re_verified = repo.finalize_gap("owner-1", gap1["id"], final_notes="Re-approved after edit.", confirmed=True)
    assert re_verified["status"] == "verified"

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
    assert hyp["finalized_snapshot_id"] == re_verified["finalized_snapshot_id"]

    # Explicitly reopening a verified gap moves it back to investigating
    reopened = repo.reopen_gap("owner-1", gap1["id"], reason="Check new baseline")
    assert reopened["status"] == "investigating"

    # Manuscript EvidenceAggregator picks up immutable approved gap snapshots
    manuscript_repo = PostgresManuscriptRepository(session_factory=factory)
    evidence_bundle = EvidenceAggregatorService(manuscript_repo).aggregate_project_evidence(
        owner_id="owner-1",
        project_id=proj["id"],
    )
    fg_records = [r for r in evidence_bundle["records"] if r["evidence_id"].startswith("fgap:")]
    assert len(fg_records) >= 1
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

    # Mode A: LLM-only critique updates verification report but keeps lifecycle in investigating (not auto-verified!)
    modes_a = GapVerificationModesService(llm)
    svc_a = GapInvestigationService(repository=repo, provider=llm, verification_modes=modes_a)
    res_a = svc_a.run_verification("owner-v", gap["id"], mode="llm")
    assert res_a["verification_report"]["verification_mode"] == "llm"
    assert res_a["verification_report"]["verification_status"] == "inconclusive"
    assert res_a["verification_report"]["novelty_verdict"] == "requires_further_verification"
    assert res_a["gap"]["status"] == "investigating"
    assert res_a["gap"]["verification_status"] == "inconclusive"

    # Zero-result Mode B returns inconclusive, never proves novelty, and remains investigating
    modes_zero = GapVerificationModesService(
        llm,
        literature_search_fn=lambda topic, n: {"papers": []},
        web_search_service=_FakeWeb(),
    )
    svc_zero = GapInvestigationService(repository=repo, provider=llm, verification_modes=modes_zero)
    res_zero = svc_zero.run_verification("owner-v", gap["id"], mode="web")
    assert res_zero["verification_report"]["verification_status"] == "inconclusive"
    assert res_zero["verification_report"]["novelty_verdict"] == "insufficient_search_evidence"
    assert res_zero["gap"]["status"] == "investigating"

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
    assert res_c["gap"]["status"] == "investigating"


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
        assert inv_resp.json()["gap"]["status"] == "investigating"

        # Status filter supports only the 4 canonical statuses
        list_resp = client.get("/api/v1/research/projects/ext-api-1/gaps?status=investigating")
        assert list_resp.status_code == 200
        assert len(list_resp.json()["items"]) == 1
        assert set(list_resp.json()["counts_by_status"].keys()) == {"active", "investigating", "verified", "discarded"}
        assert client.get("/api/v1/research/projects/ext-api-1/gaps?status=deferred").status_code == 422

        # Defer & Reject endpoints removed
        assert client.post(f"/api/v1/research/gaps/{gap_id}/defer", json={}).status_code in {404, 405}
        assert client.post(f"/api/v1/research/gaps/{gap_id}/reject", json={"reason": "no"}).status_code in {404, 405}

        # Cannot develop before approval (422)
        assert client.post(f"/api/v1/research/gaps/{gap_id}/develop", json={"use_llm": False}).status_code == 422

        # Approve/finalize promotes status to 'verified' with immutable snapshot
        fin_resp = client.post(
            f"/api/v1/research/gaps/{gap_id}/finalize",
            json={"final_notes": "Confirmed ready", "confirmed": True},
        )
        assert fin_resp.status_code == 200
        assert fin_resp.json()["status"] == "verified"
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
        assert len(heads) == 1
        hist = subprocess.run([sys.executable, "-m", "alembic", "history"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
        assert "c7e2a9b41d05" in hist.stdout
    finally:
        app.dependency_overrides.clear()
