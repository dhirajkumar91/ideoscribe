"""Comprehensive regression tests for Manuscript Phases 1-5 fixes."""

from __future__ import annotations

import uuid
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


import api.routes.manuscript as ms_routes
from adapters.persistence.postgres_manuscript import PostgresManuscriptRepository
from adapters.storage.local_stores import LocalExperimentArtifactStore
from auth.dependencies import get_current_user
from database.models.analysis_report import AnalysisReport
from database.models.manuscript import (
    ManuscriptArtifact,
    ManuscriptCitation,
    ManuscriptClaim,
    ManuscriptExport,
    ManuscriptSection,
    ManuscriptVersion,
    ResearchManuscript,
)
from database.models.research_workspace import ResearchProject, ResearchProjectPaper
from main import app
from research_core.exceptions import ResearchInputValidationError
from research_core.services.manuscript.citation_manager import CitationManagerService, extract_in_text_keys
from research_core.services.manuscript.claim_validator import ClaimValidatorService
from research_core.services.manuscript.manuscript_registry import ManuscriptRegistry
from research_core.services.manuscript.schemas import (
    CitationPatchInput,
    ManuscriptCreateInput,
    ManuscriptExportInput,
    ManuscriptReviewActionInput,
    SectionGenerateInput,
    SectionPatchInput,
)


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
        AnalysisReport.__table__,
        ResearchProjectPaper.__table__,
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


# ---- Phase 1: Citation parser & claim validator ----


def test_extract_in_text_keys_ignores_provenance_markers_and_catches_real_keys() -> None:
    text = (
        "[literature_reported] [supporting] Paper finding [n.d.] (see [1] and [MISSING: detail]). "
        "[derived_analysis] [execution_generated] [researcher_entered] [contradicting] [potentially_solved] "
        "Actual citations: [smith2024dysarthria] and \\cite{patel2025asr}."
    )
    keys = extract_in_text_keys(text)
    assert keys == ["smith2024dysarthria", "patel2025asr"]


def test_claim_validator_clears_provenance_tags_but_keeps_unresolved_and_conflicting_novelty() -> None:
    class _MemRepo:
        def replace_manuscript_claims(self, _o, _m, rows):
            return rows

    validator = ClaimValidatorService()
    sections = [
        {
            "section_id": "s1",
            "section_type": "methodology",
            "evidence_references": ["meth:1"],
            "content": "[researcher_entered] We train a Log-Mel CNN on speaker-independent splits.",
        },
        {
            "section_id": "s2",
            "section_type": "related_work",
            "evidence_references": ["lit:1"],
            "content": "[literature_reported] Prior work reports strong results [missing2025key].",
        },
        {
            "section_id": "s3",
            "section_type": "conclusion",
            "evidence_references": ["gapv:1"],
            "content": "[derived_analysis] This is a novel architecture for dysarthric speech.",
        },
    ]
    evidence = [
        {"evidence_id": "meth:1", "evidence_type": "methodology", "verification_status": "verified", "raw_value_reference": {}},
        {"evidence_id": "lit:1", "evidence_type": "literature", "verification_status": "unverified", "raw_value_reference": {}},
        {"evidence_id": "gapv:1", "evidence_type": "research_gap", "verification_status": "conflicting", "raw_value_reference": {}},
    ]
    out = validator.validate_manuscript(
        owner_id="u1",
        manuscript={"id": "ms1"},
        sections=sections,
        evidence_records=evidence,
        citations=[],
        repo=_MemRepo(),
    )
    by_sec = {c["section_id"]: c for c in out["claims"]}
    assert by_sec["s1"]["validation_status"] == "supported"
    assert by_sec["s2"]["validation_status"] == "unsupported"
    assert "missing2025key" in by_sec["s2"]["explanation"]
    assert by_sec["s3"]["validation_status"] == "conflicting_evidence"
    assert "derived_analysis" not in by_sec["s3"]["explanation"]


# ---- Phase 2: Lifecycle approval invalidation & idempotent export ----


def test_section_edits_invalidate_approved_and_exported_status_and_export_is_idempotent(tmp_path) -> None:
    factory = _sqlite_session_factory()
    owner = "owner-1"
    pid = uuid.uuid4()
    with factory() as s, s.begin():
        s.add(ResearchProject(id=pid, external_id="ext-1", owner_id=owner, name="Lifecycle Test"))

    repo = PostgresManuscriptRepository(session_factory=factory)
    store = LocalExperimentArtifactStore(tmp_path / "store")
    reg = ManuscriptRegistry(repo, artifact_store=store)

    ms = reg.create_manuscript(owner_id=owner, project_id="ext-1", payload=ManuscriptCreateInput(title="Test Paper"))
    sections = repo.replace_outline_sections(
        owner,
        ms["id"],
        [{"section_type": "methodology", "heading": "Methodology", "order_index": 0, "evidence_references": []}],
    )
    sec_id = sections[0]["section_id"]
    reg.patch_section(owner, ms["id"], sec_id, SectionPatchInput(content="We train a speaker-independent model."))

    # Unapproved export MUST fail
    with pytest.raises(ResearchInputValidationError):
        reg.exports.export_manuscript(
            owner_id=owner,
            manuscript_id=ms["id"],
            params=ManuscriptExportInput(export_format="markdown"),
        )

    approved = reg.approve_manuscript(owner, ms["id"], ManuscriptReviewActionInput(confirm_outdated_evidence=True))
    assert approved["manuscript"]["status"] == "approved"

    # Exporting same approved version + format + venue twice returns SAME record
    exp1 = reg.exports.export_manuscript(
        owner_id=owner,
        manuscript_id=ms["id"],
        params=ManuscriptExportInput(export_format="markdown", target_venue="IEEE"),
    )
    exp2 = reg.exports.export_manuscript(
        owner_id=owner,
        manuscript_id=ms["id"],
        params=ManuscriptExportInput(export_format="markdown", target_venue="IEEE"),
    )
    assert exp1["id"] == exp2["id"]
    assert len(repo.list_manuscript_exports(owner, ms["id"])) == 1
    assert repo.get_manuscript(owner, ms["id"])["status"] == "exported"

    # Editing an exported manuscript invalidates status back to review_required
    reg.patch_section(owner, ms["id"], sec_id, SectionPatchInput(content="Updated methodology text."))
    assert repo.get_manuscript(owner, ms["id"])["status"] == "review_required"

    # Re-approve, then verify generate_section() on researcher-written text keeps it as pending_suggestion
    reg.approve_manuscript(owner, ms["id"], ManuscriptReviewActionInput(confirm_outdated_evidence=True))
    assert repo.get_manuscript(owner, ms["id"])["status"] == "approved"
    saved_sugg = reg.generate_section(owner, ms["id"], sec_id, SectionGenerateInput(save_as_suggestion=False))
    assert saved_sugg["pending_suggestion"]
    assert repo.get_manuscript(owner, ms["id"])["status"] == "approved"

    # Accepting the suggestion invalidates approval -> review_required
    reg.patch_section(
        owner,
        ms["id"],
        sec_id,
        SectionPatchInput(suggestion_action="accept", confirm_replace_researcher_text=True),
    )
    assert repo.get_manuscript(owner, ms["id"])["status"] == "review_required"

    # Re-approve AI-generated section, then direct generate_section() MUST reset approved -> review_required
    reg.approve_manuscript(owner, ms["id"], ManuscriptReviewActionInput(confirm_outdated_evidence=True))
    assert repo.get_manuscript(owner, ms["id"])["status"] == "approved"
    reg.generate_section(owner, ms["id"], sec_id, SectionGenerateInput(save_as_suggestion=False))
    assert repo.get_manuscript(owner, ms["id"])["status"] == "review_required"


# ---- Phase 3: Artifact deduplication ----


def test_manuscript_artifact_creation_is_idempotent_by_checksum() -> None:
    factory = _sqlite_session_factory()
    owner = "owner-1"
    pid = uuid.uuid4()
    with factory() as s, s.begin():
        s.add(ResearchProject(id=pid, external_id="ext-art", owner_id=owner, name="Artifact Test"))

    repo = PostgresManuscriptRepository(session_factory=factory)
    reg = ManuscriptRegistry(repo)
    ms = reg.create_manuscript(owner_id=owner, project_id="ext-art", payload=ManuscriptCreateInput(title="Art Paper"))

    base_payload = {
        "owner_id": owner,
        "manuscript_id": ms["id"],
        "artifact_kind": "figure",
        "artifact_type": "metric_comparison",
        "title": "Figure: Metric Comparison",
        "checksum": "aaa111",
        "source_artifact_ids": ["eval:1"],
    }
    first = repo.create_manuscript_artifact(base_payload)
    second = repo.create_manuscript_artifact(base_payload)
    assert first["id"] == second["id"]
    assert len(repo.list_manuscript_artifacts(owner, ms["id"], artifact_kind="figure")) == 1

    # Different checksum (changed evaluation metrics) creates a NEW artifact row
    updated = repo.create_manuscript_artifact({**base_payload, "checksum": "bbb222"})
    assert updated["id"] != first["id"]
    assert len(repo.list_manuscript_artifacts(owner, ms["id"], artifact_kind="figure")) == 2


# ---- Phase 4: Paper title fallback & researcher-editable citations ----


def test_paper_title_fallback_and_editable_citation_metadata_stay_honest() -> None:
    factory = _sqlite_session_factory()
    owner = "owner-1"
    pid = uuid.uuid4()
    rep_id = uuid.uuid4()
    paper_id = uuid.uuid4()
    with factory() as s, s.begin():
        s.add(ResearchProject(id=pid, external_id="ext-lit", owner_id=owner, name="Lit Test"))
        s.add(
            AnalysisReport(
                id=rep_id,
                analysis_type="paper_analysis",
                cache_key="ck-test-1",
                source_hashes={},
                configuration={},
                model="test-model",
                prompt_version="paper-analysis-v1",
                status="completed",
                report={"analysis": {"paper_title": "Deep Scattering Spectrum for Dysarthric Speech"}},
            )
        )
        s.add(
            ResearchProjectPaper(
                id=paper_id,
                project_id=pid,
                external_id="ext-lit:dss.pdf:1:100",
                filename="dss_2026.pdf",
                file_path="/tmp/dss.pdf",
                file_hash="abc123",
                file_size=100,
                status="analyzed",
                analysis_report_id=rep_id,
            )
        )

    repo = PostgresManuscriptRepository(session_factory=factory)
    reg = ManuscriptRegistry(repo)
    ms = reg.create_manuscript(owner_id=owner, project_id="ext-lit", payload=ManuscriptCreateInput(title="Lit Paper"))

    agg = reg.evidence.aggregate_project_evidence(owner_id=owner, project_id="ext-lit")
    lit_rec = next(r for r in agg["records"] if r["evidence_id"] == f"lit:{paper_id}")
    assert lit_rec["content_summary"] == "Deep Scattering Spectrum for Dysarthric Speech"
    assert lit_rec["verification_status"] == "unverified"
    assert set(lit_rec["provenance"]["missing_metadata"]) == {"authors", "year", "venue", "doi"}

    cits = repo.list_citations(owner, ms["id"])
    assert len(cits) == 1
    assert cits[0]["verification_status"] == "incomplete_metadata"
    assert cits[0]["bibliographic_metadata"]["title"] == "Deep Scattering Spectrum for Dysarthric Speech"
    assert cits[0]["bibliographic_metadata"]["authors"] == []

    # Partial edit stays incomplete_metadata
    partial = reg.update_citation_metadata(
        owner, ms["id"], cits[0]["id"], CitationPatchInput(authors=["E. Erfan"], year="2026")
    )
    assert partial["verification_status"] == "incomplete_metadata"
    assert set(partial["missing_fields"]) == {"venue", "doi"}

    # Full edit moves to content_inspected (analysis_report_id exists) and survives sync_from_evidence
    full = reg.update_citation_metadata(
        owner,
        ms["id"],
        cits[0]["id"],
        CitationPatchInput(venue="IEEE TASLP", doi="10.1109/TASLP.2026.12345"),
    )
    assert full["verification_status"] == "content_inspected"
    assert full["missing_fields"] == []

    CitationManagerService().sync_from_evidence(
        owner_id=owner,
        manuscript_id=ms["id"],
        raw_evidence=agg["raw"],
        citation_style="IEEE",
        repo=repo,
    )
    after = repo.list_citations(owner, ms["id"])[0]
    assert after["bibliographic_metadata"]["authors"] == ["E. Erfan"]
    assert after["doi"] == "10.1109/TASLP.2026.12345"


# ---- Phase 5: Canonical project ID & HTTP 404 ----


def test_list_project_manuscripts_returns_canonical_id_and_404_for_missing_or_foreign(monkeypatch) -> None:
    factory = _sqlite_session_factory()
    owner_a = "user-a"
    owner_b = "user-b"
    pid_a = uuid.uuid4()
    pid_b = uuid.uuid4()
    with factory() as s, s.begin():
        s.add(ResearchProject(id=pid_a, external_id="ext-a", owner_id=owner_a, name="Proj A"))
        s.add(ResearchProject(id=pid_b, external_id="ext-b", owner_id=owner_b, name="Proj B"))

    repo = PostgresManuscriptRepository(session_factory=factory)
    monkeypatch.setattr(ms_routes, "_registry", lambda: ManuscriptRegistry(repo))
    app.dependency_overrides[get_current_user] = lambda: {"id": owner_a, "role": "researcher"}
    try:
        client = TestClient(app)
        ok = client.get("/api/projects/ext-a/manuscripts")
        assert ok.status_code == 200
        assert ok.json()["project_id"] == str(pid_a)
        assert ok.json()["manuscripts"] == []

        missing = client.get(f"/api/projects/{uuid.uuid4()}/manuscripts")
        assert missing.status_code == 404

        foreign = client.get(f"/api/projects/{pid_b}/manuscripts")
        assert foreign.status_code == 404
    finally:
        app.dependency_overrides.clear()
