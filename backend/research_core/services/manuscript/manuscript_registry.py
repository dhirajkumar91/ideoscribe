"""Unified orchestration container coordinating all Phase 9 Manuscript services."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.providers.llm.base import LLMProvider
from research_core.services.manuscript.citation_manager import CitationManagerService
from research_core.services.manuscript.claim_validator import ClaimValidatorService
from research_core.services.manuscript.evidence_aggregator import EvidenceAggregatorService
from research_core.services.manuscript.export_service import ManuscriptExportService
from research_core.services.manuscript.figure_generator import FigureGeneratorService
from research_core.services.manuscript.outline_generator import OutlineGeneratorService
from research_core.services.manuscript.review_service import ManuscriptReviewService
from research_core.services.manuscript.schemas import (
    CitationPatchInput,
    CitationValidateInput,
    FigureGenerateInput,
    ManuscriptCreateInput,
    ManuscriptExportInput,
    ManuscriptReviewActionInput,
    ManuscriptUpdateInput,
    OutlineGenerateInput,
    OutlinePatchInput,
    SectionGenerateInput,
    SectionPatchInput,
    SectionRewriteInput,
    TableGenerateInput,
)
from research_core.services.manuscript.table_generator import TableGeneratorService
from research_core.services.manuscript.versioning_service import ManuscriptVersioningService
from research_core.services.manuscript.writing_engine import ScientificWritingEngine
from research_core.storage.base import ExperimentArtifactStore


class ManuscriptRegistry:
    """Facade composing evidence aggregation, outline, writing, citations, claims, figures/tables, versioning, review, and export."""

    def __init__(
        self,
        repository: Any,
        *,
        llm_provider: LLMProvider | None = None,
        artifact_store: ExperimentArtifactStore | None = None,
    ) -> None:
        self.repo = repository
        self.evidence = EvidenceAggregatorService(repository)
        self.outlines = OutlineGeneratorService()
        self.writer = ScientificWritingEngine(llm_provider=llm_provider)
        self.citations = CitationManagerService()
        self.claims = ClaimValidatorService()
        self.figures = FigureGeneratorService(repository, artifact_store=artifact_store)
        self.tables = TableGeneratorService(repository)
        self.versioning = ManuscriptVersioningService(repository)
        self.review = ManuscriptReviewService(repository, self.versioning)
        self.exports = ManuscriptExportService(repository, artifact_store=artifact_store)

    def create_manuscript(self, *, owner_id: str, project_id: str, payload: ManuscriptCreateInput) -> dict[str, Any]:
        agg = self.evidence.aggregate_project_evidence(owner_id=owner_id, project_id=project_id)
        canonical_project_id = agg["project"]["id"]
        ms = self.repo.create_manuscript(
            {
                "owner_id": owner_id,
                "project_id": canonical_project_id,
                "title": payload.title,
                "research_area": payload.research_area,
                "manuscript_type": payload.manuscript_type,
                "target_venue": payload.target_venue,
                "citation_style": payload.citation_style,
                "language": payload.language,
                "status": "draft",
                "evidence_snapshot_digest": agg["snapshot_digest"],
                "evidence_snapshot": {"records": agg["records"], "coverage": agg["coverage"]},
                "created_by": owner_id,
            }
        )
        self.citations.sync_from_evidence(
            owner_id=owner_id,
            manuscript_id=ms["id"],
            raw_evidence=agg["raw"],
            citation_style=payload.citation_style,
            repo=self.repo,
        )
        return ms

    def _current_evidence_digest(self, owner_id: str, ms: dict[str, Any]) -> str:
        """Digest the manuscript's evidence is compared against to detect staleness.

        Papers written from a research gap are grounded in the gap's approved snapshot, so they are
        outdated only when that gap gets a different approved snapshot; project experiment records
        do not affect them.
        """
        if ms.get("source_gap_id"):
            try:
                from research_core.services.gap_development.eligibility import VerifiedGapEligibilityService

                bundle = VerifiedGapEligibilityService(
                    session_factory=self.repo._session_factory
                ).verify_gap_eligible_for_development(owner_id, ms["source_gap_id"])
                return bundle.snapshot_digest
            except Exception:  # noqa: BLE001 - a reopened gap must not block reading the paper
                return ms.get("evidence_snapshot_digest") or ""
        agg = self.evidence.aggregate_project_evidence(owner_id=owner_id, project_id=ms["project_id"])
        return agg["snapshot_digest"]

    def get_manuscript_bundle(self, owner_id: str, manuscript_id: str) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        staleness = self.versioning.check_evidence_staleness(
            manuscript=ms, current_digest=self._current_evidence_digest(owner_id, ms)
        )
        return {
            "manuscript": ms,
            "sections": self.repo.list_sections(owner_id, manuscript_id),
            "citations": self.repo.list_citations(owner_id, manuscript_id),
            "claims": self.repo.list_manuscript_claims(owner_id, manuscript_id),
            "artifacts": self.repo.list_manuscript_artifacts(owner_id, manuscript_id),
            "versions": self.repo.list_manuscript_versions(owner_id, manuscript_id),
            "exports": self.repo.list_manuscript_exports(owner_id, manuscript_id),
            "staleness": staleness,
            "supported_export_formats": self.exports.supported_formats(),
        }

    def update_manuscript_metadata(
        self, owner_id: str, manuscript_id: str, payload: ManuscriptUpdateInput
    ) -> dict[str, Any]:
        ms = self.repo.update_manuscript(owner_id, manuscript_id, payload.model_dump(exclude_none=True))
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        return ms

    def refresh_evidence(self, owner_id: str, manuscript_id: str) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        if ms.get("source_gap_id"):
            raise ResearchInputValidationError(
                "This paper is grounded in its research gap's approved snapshot, not project evidence; "
                "write a new paper from the gap to use newer evidence."
            )
        agg = self.evidence.aggregate_project_evidence(owner_id=owner_id, project_id=ms["project_id"])
        updated = self.repo.update_manuscript(
            owner_id,
            manuscript_id,
            {
                "evidence_snapshot_digest": agg["snapshot_digest"],
                "evidence_snapshot": {"records": agg["records"], "coverage": agg["coverage"]},
            },
        )
        self.citations.sync_from_evidence(
            owner_id=owner_id,
            manuscript_id=manuscript_id,
            raw_evidence=agg["raw"],
            citation_style=updated["citation_style"],  # type: ignore[index]
            repo=self.repo,
        )
        return {
            "manuscript_id": manuscript_id,
            "snapshot_digest": agg["snapshot_digest"],
            "records": agg["records"],
            "coverage": agg["coverage"],
        }

    def generate_outline(
        self, owner_id: str, manuscript_id: str, payload: OutlineGenerateInput
    ) -> list[dict[str, Any]]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        agg = self.evidence.aggregate_project_evidence(owner_id=owner_id, project_id=ms["project_id"])
        specs = self.outlines.generate_outline(
            manuscript_type=ms["manuscript_type"],
            coverage=agg["coverage"],
            include_planned_sections=payload.include_planned_sections,
        )
        return self.repo.replace_outline_sections(
            owner_id,
            manuscript_id,
            [s.model_dump(mode="json") for s in specs],
        )

    def patch_outline(self, owner_id: str, manuscript_id: str, payload: OutlinePatchInput) -> list[dict[str, Any]]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        return self.repo.replace_outline_sections(
            owner_id,
            manuscript_id,
            [s.model_dump(mode="json") for s in payload.sections],
        )

    def generate_section(
        self, owner_id: str, manuscript_id: str, section_id: str, payload: SectionGenerateInput
    ) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        sec = self.repo.get_section(owner_id, manuscript_id, section_id)
        if ms is None or sec is None:
            raise AnalysisNotFoundError("Manuscript or section not found.")
        if ms.get("source_gap_id"):
            raise ResearchInputValidationError(
                "Sections of a paper written from a research gap are regenerated with the paper writer "
                "(POST /manuscripts/{id}/paper/sections/{section_id}/regenerate)."
            )
        agg = self.evidence.aggregate_project_evidence(owner_id=owner_id, project_id=ms["project_id"])
        citations = self.repo.list_citations(owner_id, manuscript_id)
        all_secs = self.repo.list_sections(owner_id, manuscript_id)
        draft = self.writer.generate_section(
            manuscript=ms,
            section=sec,
            evidence_records=agg["records"],
            citations=citations,
            raw_evidence=agg["raw"],
            approved_context=all_secs,
            params=payload,
        )
        if payload.save_as_suggestion or (sec.get("content") and not sec.get("ai_generated")):
            updated_sec = self.repo.update_section(
                owner_id,
                manuscript_id,
                section_id,
                {
                    "pending_suggestion": draft["content"],
                    "suggestion_metadata": draft["generation_metadata"],
                    "evidence_references": draft["evidence_references"],
                    "citation_references": draft["citation_references"],
                },
                actor="ai_writer",
            )
        else:
            updated_sec = self.repo.update_section(
                owner_id,
                manuscript_id,
                section_id,
                {
                    "content": draft["content"],
                    "status": "review_required",
                    "ai_generated": True,
                    "evidence_references": draft["evidence_references"],
                    "citation_references": draft["citation_references"],
                    "generation_metadata": draft["generation_metadata"],
                },
                actor="ai_writer",
            )
            if sec["section_type"] == "abstract":
                self.repo.update_manuscript(owner_id, manuscript_id, {"abstract": draft["content"], "status": "review_required"})
            elif ms["status"] in {"draft", "approved", "exported"}:
                self.repo.update_manuscript(owner_id, manuscript_id, {"status": "review_required"})

        sections_now = self.repo.list_sections(owner_id, manuscript_id)
        artifacts = self.repo.list_manuscript_artifacts(owner_id, manuscript_id)
        self.versioning.create_snapshot(
            owner_id=owner_id,
            manuscript=self.repo.get_manuscript(owner_id, manuscript_id) or ms,
            sections=sections_now,
            citations=citations,
            artifacts=artifacts,
            change_summary=f"AI section draft generated for {sec['heading']}",
            created_by=owner_id,
        )
        return updated_sec  # type: ignore[return-value]

    def rewrite_section(
        self, owner_id: str, manuscript_id: str, section_id: str, payload: SectionRewriteInput
    ) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        sec = self.repo.get_section(owner_id, manuscript_id, section_id)
        if ms is None or sec is None:
            raise AnalysisNotFoundError("Manuscript or section not found.")
        citations = self.repo.list_citations(owner_id, manuscript_id)
        rewritten = self.writer.rewrite_section(manuscript=ms, section=sec, citations=citations, params=payload)
        if payload.save_as_suggestion or not sec.get("ai_generated"):
            updates = {
                "pending_suggestion": rewritten["suggested_content"],
                "suggestion_metadata": rewritten["metadata"],
            }
        else:
            updates = {
                "content": rewritten["suggested_content"],
                "ai_generated": True,
                "status": "review_required",
                "generation_metadata": rewritten["metadata"],
            }
        return self.repo.update_section(owner_id, manuscript_id, section_id, updates, actor="ai_writer")  # type: ignore[return-value]

    def patch_section(
        self, owner_id: str, manuscript_id: str, section_id: str, payload: SectionPatchInput
    ) -> dict[str, Any]:
        updated = self.review.patch_section(
            owner_id=owner_id, manuscript_id=manuscript_id, section_id=section_id, patch=payload, actor="researcher"
        )
        # Any researcher content edit or accepted AI suggestion invalidates prior approval/export status.
        if payload.content is not None or payload.suggestion_action == "accept":
            ms = self.repo.get_manuscript(owner_id, manuscript_id)
            if ms and ms.get("status") in {"approved", "exported"}:
                self.repo.update_manuscript(owner_id, manuscript_id, {"status": "review_required"})
        return updated

    def validate_citations(
        self, owner_id: str, manuscript_id: str, payload: CitationValidateInput
    ) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        sections = self.repo.list_sections(owner_id, manuscript_id)
        citations = self.repo.list_citations(owner_id, manuscript_id)
        return self.citations.validate_citations(
            owner_id=owner_id,
            manuscript=ms,
            sections=sections,
            citations=citations,
            citation_style=payload.citation_style,
            renumber_ieee=payload.renumber_ieee,
            verified_dois=payload.verified_dois,
            inspected_paper_ids=payload.inspected_paper_ids,
            repo=self.repo,
        )

    def update_citation_metadata(
        self, owner_id: str, manuscript_id: str, citation_id: str, payload: CitationPatchInput
    ) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        existing = self.repo.get_citation(owner_id, manuscript_id, citation_id)
        if existing is None:
            raise AnalysisNotFoundError(f"Citation '{citation_id}' not found.")

        meta = dict(existing.get("bibliographic_metadata") or {})
        if payload.title is not None:
            meta["title"] = payload.title.strip() or None
            meta["title_source"] = "researcher_entered" if meta["title"] else None
        if payload.authors is not None:
            meta["authors"] = [a.strip() for a in payload.authors if a and a.strip()]
        if payload.year is not None:
            clean_yr = payload.year.strip()
            meta["year"] = clean_yr or None
            if clean_yr and len(clean_yr) == 4 and clean_yr.isdigit():
                meta["published_date"] = f"{clean_yr}-01-01"
            elif not clean_yr:
                meta["published_date"] = None
        if payload.venue is not None:
            meta["venue"] = payload.venue.strip() or None

        doi = existing.get("doi") if payload.doi is None else (payload.doi.strip() or None)
        source_url = existing.get("source_url") if payload.source_url is None else (payload.source_url.strip() or None)

        missing: list[str] = []
        if not meta.get("authors"):
            missing.append("authors")
        if not meta.get("title"):
            missing.append("title")
        if not meta.get("year"):
            missing.append("year")
        if not meta.get("venue"):
            missing.append("venue")
        if not doi:
            missing.append("doi")

        ver_status = (
            "incomplete_metadata"
            if missing
            else ("content_inspected" if meta.get("analysis_report_id") else "metadata_exists")
        )
        from research_core.services.manuscript.citation_manager import format_citation_entry

        formatted = format_citation_entry(
            meta=meta,
            style=existing.get("citation_style") or ms.get("citation_style") or "IEEE",
            number=existing.get("reference_number"),
            doi=doi,
            source_url=source_url,
        )
        updated = self.repo.update_citation(
            owner_id,
            manuscript_id,
            citation_id,
            {
                "bibliographic_metadata": meta,
                "doi": doi,
                "source_url": source_url,
                "missing_fields": missing,
                "verification_status": ver_status,
                "formatted_reference": formatted,
            },
        )
        if updated is None:
            raise AnalysisNotFoundError(f"Citation '{citation_id}' not found.")
        return updated

    def validate_claims(self, owner_id: str, manuscript_id: str) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        agg = self.evidence.aggregate_project_evidence(owner_id=owner_id, project_id=ms["project_id"])
        sections = self.repo.list_sections(owner_id, manuscript_id)
        citations = self.repo.list_citations(owner_id, manuscript_id)
        return self.claims.validate_manuscript(
            owner_id=owner_id,
            manuscript=ms,
            sections=sections,
            evidence_records=agg["records"],
            citations=citations,
            repo=self.repo,
        )

    def generate_figure(self, owner_id: str, manuscript_id: str, payload: FigureGenerateInput) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        agg = self.evidence.aggregate_project_evidence(owner_id=owner_id, project_id=ms["project_id"])
        return self.figures.generate_figure(
            owner_id=owner_id, manuscript=ms, raw_evidence=agg["raw"], params=payload
        )

    def generate_table(self, owner_id: str, manuscript_id: str, payload: TableGenerateInput) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        agg = self.evidence.aggregate_project_evidence(owner_id=owner_id, project_id=ms["project_id"])
        return self.tables.generate_table(
            owner_id=owner_id, manuscript=ms, raw_evidence=agg["raw"], params=payload
        )

    def approve_manuscript(
        self, owner_id: str, manuscript_id: str, payload: ManuscriptReviewActionInput
    ) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        if (ms.get("generation_state") or {}).get("status") in {"running", "paused"}:
            raise ResearchInputValidationError("Finish generating the paper before approving it.")
        return self.review.approve_manuscript(
            owner_id=owner_id,
            manuscript_id=manuscript_id,
            action=payload,
            current_evidence_digest=self._current_evidence_digest(owner_id, ms),
            approver=owner_id,
        )

    def reject_manuscript(
        self, owner_id: str, manuscript_id: str, payload: ManuscriptReviewActionInput
    ) -> dict[str, Any]:
        return self.review.reject_manuscript(
            owner_id=owner_id, manuscript_id=manuscript_id, action=payload, reviewer=owner_id
        )

    def export_manuscript(
        self, owner_id: str, manuscript_id: str, payload: ManuscriptExportInput
    ) -> dict[str, Any]:
        return self.exports.export_manuscript(owner_id=owner_id, manuscript_id=manuscript_id, params=payload)
