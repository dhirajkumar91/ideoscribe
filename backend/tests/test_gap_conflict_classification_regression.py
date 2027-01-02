"""Six regression scenarios for gap conflict classification, deduplication, and novelty metadata handling."""

from __future__ import annotations

from typing import Any

from research_core.services.manuscript.claim_validator import ClaimValidatorService
from research_core.services.manuscript.evidence_aggregator import EvidenceAggregatorService


class _FakeAggRepo:
    def __init__(self, gap_verifications: list[dict[str, Any]]) -> None:
        self._gvs = gap_verifications

    def collect_project_artifacts_for_evidence(self, owner_id: str, project_id: str) -> dict[str, Any]:
        return {
            "project": {"id": project_id, "owner_id": owner_id, "external_id": project_id, "name": "Test"},
            "papers": [],
            "reports": [],
            "finalized_gaps": [],
            "gap_verifications": self._gvs,
            "hypotheses": [],
            "solution_designs": [],
            "methodologies": [],
            "datasets": [],
            "dataset_versions": [],
            "dataset_splits": [],
            "model_designs": [],
            "architecture_versions": [],
            "code_projects": [],
            "code_versions": [],
            "environments": [],
            "experiments": [],
            "experiment_configs": [],
            "experiment_runs": [],
            "evaluations": [],
            "statistical_analyses": [],
            "ablation_studies": [],
            "error_reports": [],
            "robustness_evaluations": [],
            "reproducibility_manifests": [],
        }


class _MemClaimRepo:
    def replace_manuscript_claims(self, _o: str, _m: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return rows


def _validate(evidence_records: list[dict[str, Any]], sentence: str, section_type: str = "conclusion") -> dict[str, Any]:
    ev_ids = [e["evidence_id"] for e in evidence_records]
    out = ClaimValidatorService().validate_manuscript(
        owner_id="owner-1",
        manuscript={"id": "ms-1"},
        sections=[{"section_id": "sec-1", "section_type": section_type, "evidence_references": ev_ids, "content": sentence}],
        evidence_records=evidence_records,
        citations=[],
        repo=_MemClaimRepo(),
    )
    return out["claims"][0]


# 1. verified_open with 0 potentially_solved and 0 contradicting allows a verified novelty claim
def test_verified_open_gap_allows_novelty_claim_as_supported() -> None:
    agg = EvidenceAggregatorService(
        _FakeAggRepo([
            {
                "id": "gv-1",
                "gap_id": "MDG-01",
                "gap_title": "Gap A",
                "verification_status": "verified_open",
                "novelty_verdict": "novel",
                "supporting_count": 2,
                "contradicting_count": 0,
                "potentially_solved_count": 0,
                "evidence": [
                    {"id": "e1", "stance": "supporting", "source_title": "Paper One", "explanation": "Supports gap."},
                    {"id": "e2", "stance": "supporting", "source_title": "Paper Two", "explanation": "Supports gap."},
                ],
                "created_at": "2027-01-01T00:00:00+00:00",
            }
        ])
    ).aggregate_project_evidence(owner_id="owner-1", project_id="p-1")
    claim = _validate(agg["records"], "We propose a novel bottleneck layer for dysarthric speech.")
    assert claim["validation_status"] == "supported"


# 2. potentially_solved > 0 with contradicting == 0 -> requires_researcher_review (NOT conflicting_evidence)
def test_potentially_solved_overlap_flags_requires_researcher_review_not_conflicting() -> None:
    agg = EvidenceAggregatorService(
        _FakeAggRepo([
            {
                "id": "gv-old",
                "gap_id": "MDG-01",
                "gap_title": "Gap A",
                "verification_status": "partially_solved",
                "novelty_verdict": "already_addressed",
                "supporting_count": 1,
                "contradicting_count": 0,
                "potentially_solved_count": 3,
                "evidence": [
                    {"id": "e1", "stance": "potentially_solved", "source_title": "Overlap A", "explanation": "Partial."},
                    {"id": "e2", "stance": "potentially_solved", "source_title": "Overlap B", "explanation": "Partial."},
                    {"id": "e3", "stance": "potentially_solved", "source_title": "Overlap C", "explanation": "Partial."},
                ],
                "created_at": "2026-12-22T05:55:51+00:00",
            },
            {
                "id": "gv-new",
                "gap_id": "MDG-01",
                "gap_title": "Gap A",
                "verification_status": "partially_verified",
                "novelty_verdict": "novel",
                "supporting_count": 2,
                "contradicting_count": 0,
                "potentially_solved_count": 0,
                "evidence": [],
                "created_at": "2026-12-22T06:02:29+00:00",
            },
        ])
    ).aggregate_project_evidence(owner_id="owner-1", project_id="p-1")
    # Overlap records must NOT be labeled direct conflicting
    gapevs = [r for r in agg["records"] if r["evidence_id"].startswith("gapev:")]
    assert all(r["verification_status"] == "inconclusive" for r in gapevs)
    assert all(r["provenance"]["overlap_type"] == "prior_work_overlap" for r in gapevs)

    claim = _validate(agg["records"], "We present a novel architecture for dysarthric speech.")
    assert claim["validation_status"] == "requires_researcher_review"
    assert "3 potentially overlapping paper(s)" in claim["explanation"]


# 3. Direct contradicting evidence still flags conflicting_evidence
def test_direct_contradicting_evidence_flags_conflicting_evidence() -> None:
    agg = EvidenceAggregatorService(
        _FakeAggRepo([
            {
                "id": "gv-con",
                "gap_id": "MDG-01",
                "gap_title": "Gap A",
                "verification_status": "partially_verified",
                "novelty_verdict": "challenged_by_literature",
                "supporting_count": 1,
                "contradicting_count": 1,
                "potentially_solved_count": 0,
                "evidence": [
                    {"id": "c1", "stance": "contradicting", "source_title": "Refuting Paper", "explanation": "Refutes gap premise."},
                ],
                "created_at": "2027-01-01T00:00:00+00:00",
            }
        ])
    ).aggregate_project_evidence(owner_id="owner-1", project_id="p-1")
    con_ev = next(r for r in agg["records"] if r["evidence_id"] == "gapev:c1")
    assert con_ev["verification_status"] == "conflicting"
    claim = _validate(agg["records"], "We propose a novel method refuting prior assumptions.")
    assert claim["validation_status"] == "conflicting_evidence"


# 4. partially_verified does NOT satisfy gap_verified_unsolved
def test_partially_verified_does_not_satisfy_verified_open_novelty_check() -> None:
    agg = EvidenceAggregatorService(
        _FakeAggRepo([
            {
                "id": "gv-pv",
                "gap_id": "MDG-01",
                "gap_title": "Gap A",
                "verification_status": "partially_verified",
                "novelty_verdict": "novel",
                "supporting_count": 2,
                "contradicting_count": 0,
                "potentially_solved_count": 0,
                "evidence": [],
                "created_at": "2027-01-01T00:00:00+00:00",
            }
        ])
    ).aggregate_project_evidence(owner_id="owner-1", project_id="p-1")
    gv_rec = next(r for r in agg["records"] if r["evidence_id"] == "gapv:gv-pv")
    assert gv_rec["verification_status"] == "inconclusive"
    claim = _validate(agg["records"], "This introduces a novel training objective.")
    assert claim["validation_status"] == "requires_researcher_review"
    assert "verified_open" in claim["explanation"]


# 5. Multiple historical reports preserve audit rows, mark latest, and deduplicate duplicate papers
def test_multiple_gap_reports_mark_latest_and_deduplicate_papers() -> None:
    agg = EvidenceAggregatorService(
        _FakeAggRepo([
            {
                "id": "gv-1",
                "gap_id": "MDG-01",
                "gap_title": "Gap A",
                "verification_status": "partially_solved",
                "novelty_verdict": "already_addressed",
                "supporting_count": 1,
                "contradicting_count": 0,
                "potentially_solved_count": 1,
                "evidence": [
                    {"id": "e-dup-1", "stance": "supporting", "source_title": "Shared Paper", "explanation": "Earlier"},
                    {"id": "e-ov-1", "stance": "potentially_solved", "source_title": "Overlap Paper", "explanation": "Overlap"},
                ],
                "created_at": "2026-12-22T05:55:51+00:00",
            },
            {
                "id": "gv-2",
                "gap_id": "MDG-01",
                "gap_title": "Gap A",
                "verification_status": "partially_verified",
                "novelty_verdict": "novel",
                "supporting_count": 1,
                "contradicting_count": 0,
                "potentially_solved_count": 0,
                "evidence": [
                    {"id": "e-dup-2", "stance": "supporting", "source_title": "shared paper", "explanation": "Latest"},
                ],
                "created_at": "2026-12-22T06:02:29+00:00",
            },
        ])
    ).aggregate_project_evidence(owner_id="owner-1", project_id="p-1")
    gv_recs = {r["evidence_id"]: r for r in agg["records"] if r["evidence_id"].startswith("gapv:")}
    assert set(gv_recs) == {"gapv:gv-1", "gapv:gv-2"}  # historical preserved
    assert gv_recs["gapv:gv-2"]["provenance"]["is_latest_for_gap"] is True
    assert gv_recs["gapv:gv-1"]["provenance"]["is_latest_for_gap"] is False

    ge_recs = {r["evidence_id"]: r for r in agg["records"] if r["evidence_id"].startswith("gapev:")}
    assert ge_recs["gapev:e-dup-2"]["provenance"]["is_duplicate_across_reports"] is False  # latest seen first
    assert ge_recs["gapev:e-dup-1"]["provenance"]["is_duplicate_across_reports"] is True  # older duplicate flagged
    assert ge_recs["gapev:e-ov-1"]["provenance"]["is_duplicate_across_reports"] is False  # historical overlap kept visible


# 6. Summary text includes all counts/status and verdict=novel does NOT self-trigger novelty claim
def test_metadata_verdict_novel_does_not_self_trigger_and_summary_includes_all_counts() -> None:
    agg = EvidenceAggregatorService(
        _FakeAggRepo([
            {
                "id": "gv-1",
                "gap_id": "MDG-01",
                "gap_title": "Interaction Between Depth and Interpretability",
                "verification_status": "partially_solved",
                "novelty_verdict": "already_addressed",
                "supporting_count": 2,
                "contradicting_count": 0,
                "potentially_solved_count": 3,
                "evidence": [],
                "created_at": "2026-12-22T05:55:51+00:00",
            }
        ])
    ).aggregate_project_evidence(owner_id="owner-1", project_id="p-1")
    gv_rec = next(r for r in agg["records"] if r["evidence_id"] == "gapv:gv-1")
    summ = gv_rec["content_summary"]
    assert "status: partially_solved" in summ
    assert "2 supporting" in summ
    assert "0 contradicting" in summ
    assert "3 potentially overlapping prior works" in summ

    # Machine verdict=novel / verdict: novel strings MUST NOT trigger novelty claim errors
    claim_eq = _validate(agg["records"], "[derived_analysis] Gap A: verdict=novel, supporting=2, contradicting=0.", "methodology")
    assert claim_eq["validation_status"] == "supported"
    claim_col = _validate(agg["records"], gv_rec["content_summary"], "methodology")
    assert claim_col["validation_status"] == "supported"
