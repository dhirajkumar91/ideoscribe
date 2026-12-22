"""Immutable, versioned Research -> Development Context Package handoff service."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from adapters.persistence.postgres_orchestration import PostgresOrchestrationRepository
from adapters.persistence.postgres_research import PostgresResearchRepository
from research_core.exceptions import (
    AnalysisNotFoundError,
    ResearchInputValidationError,
)


class ResearchContextHandoffService:
    """Packages exact source paper IDs, analysis versions, gap evidence, citations, and SHA-256 digest."""

    def __init__(
        self,
        *,
        orchestration_repo: PostgresOrchestrationRepository | None = None,
        research_repo: PostgresResearchRepository | None = None,
    ) -> None:
        self.repo = orchestration_repo or PostgresOrchestrationRepository()
        self.research_repo = research_repo or PostgresResearchRepository()

    def _build_immutable_payload(
        self,
        *,
        owner_id: str,
        project_id: str,
        selected_gap_id: str | None,
        paper_ids: list[str],
        document_ids: list[str],
        file_hashes: list[str],
        analysis_report_refs: list[dict[str, Any]],
        gap_report_ref: dict[str, Any] | None,
        supporting_evidence: list[dict[str, Any]],
        contradicting_evidence: list[dict[str, Any]],
        citations: list[dict[str, Any]],
        doi_or_url_refs: list[str],
        page_references: list[dict[str, Any]],
        model_provenance: list[dict[str, Any]],
        research_configuration: dict[str, Any],
    ) -> dict[str, Any]:
        # Validate referenced analysis reports exist (fail loudly on missing IDs; never silently omit)
        validated_analysis_refs: list[dict[str, Any]] = []
        for ref in analysis_report_refs:
            aid = str(ref.get("analysis_id") or "").strip()
            if not aid:
                continue
            saved = self.research_repo.get_paper_analysis(aid)
            if saved is None:
                raise AnalysisNotFoundError(
                    f"Referenced paper analysis '{aid}' could not be found in canonical storage."
                )
            src_meta = saved.get("source_metadata") or {}
            prov_meta = (saved.get("metadata") or {}).get("provider") or {}
            validated_analysis_refs.append(
                {
                    "analysis_id": aid,
                    "prompt_version": ref.get("prompt_version") or src_meta.get("prompt_version") or "paper-analysis-v1",
                    "source_sha256": src_meta.get("source_sha256"),
                    "document_name": saved.get("document_name"),
                    "provider": prov_meta.get("provider"),
                    "model": prov_meta.get("model"),
                }
            )

        return {
            "project_id": str(project_id),
            "owner_id": owner_id,
            "selected_gap_id": str(selected_gap_id) if selected_gap_id else None,
            "source_paper_ids": [str(p) for p in paper_ids],
            "document_ids": [str(d) for d in document_ids],
            "file_hashes": [str(h) for h in file_hashes],
            "analysis_report_refs": validated_analysis_refs,
            "gap_report_ref": dict(gap_report_ref or {}) if gap_report_ref else None,
            "supporting_evidence": list(supporting_evidence),
            "contradicting_evidence": list(contradicting_evidence),
            "citations": list(citations),
            "doi_or_url_refs": list(dict.fromkeys(doi_or_url_refs)),
            "page_references": list(page_references),
            "model_provenance": list(model_provenance),
            "research_configuration": dict(research_configuration),
            "packaged_at": datetime.now(timezone.utc).isoformat(),
        }

    def create_package(
        self,
        *,
        owner_id: str,
        project_id: str,
        title: str,
        selected_gap_id: str | None = None,
        paper_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        file_hashes: list[str] | None = None,
        analysis_report_refs: list[dict[str, Any]] | None = None,
        gap_report_ref: dict[str, Any] | None = None,
        supporting_evidence: list[dict[str, Any]] | None = None,
        contradicting_evidence: list[dict[str, Any]] | None = None,
        citations: list[dict[str, Any]] | None = None,
        doi_or_url_refs: list[str] | None = None,
        page_references: list[dict[str, Any]] | None = None,
        model_provenance: list[dict[str, Any]] | None = None,
        research_configuration: dict[str, Any] | None = None,
        refresh_reason: str = "Develop this research idea context snapshot",
    ) -> dict[str, Any]:
        payload = self._build_immutable_payload(
            owner_id=owner_id,
            project_id=project_id,
            selected_gap_id=selected_gap_id,
            paper_ids=paper_ids or [],
            document_ids=document_ids or [],
            file_hashes=file_hashes or [],
            analysis_report_refs=analysis_report_refs or [],
            gap_report_ref=gap_report_ref,
            supporting_evidence=supporting_evidence or [],
            contradicting_evidence=contradicting_evidence or [],
            citations=citations or [],
            doi_or_url_refs=doi_or_url_refs or [],
            page_references=page_references or [],
            model_provenance=model_provenance or [],
            research_configuration=research_configuration or {},
        )
        return self.repo.create_context_package(
            owner_id=owner_id,
            project_id=project_id,
            title=title,
            payload=payload,
            selected_gap_id=selected_gap_id,
            refresh_reason=refresh_reason,
        )

    def get_package(
        self,
        owner_id: str,
        package_id: str,
        *,
        version_number: int | None = None,
        expected_digest: str | None = None,
    ) -> dict[str, Any]:
        return self.repo.get_context_package(
            owner_id,
            package_id,
            version_number=version_number,
            expected_digest=expected_digest,
        )

    def verify_and_recover(
        self,
        *,
        owner_id: str,
        package_id: str,
        expected_version: int | None = None,
        expected_digest: str | None = None,
    ) -> dict[str, Any]:
        """Recover exact referenced version & verify checksum without ever silently substituting newer versions."""
        pkg = self.repo.get_context_package(
            owner_id,
            package_id,
            version_number=expected_version,
            expected_digest=expected_digest,
        )
        active = pkg.get("active_version") or {}
        if expected_version is not None and active.get("version_number") != expected_version:
            raise ResearchInputValidationError(
                f"Context version mismatch: expected v{expected_version}, found v{active.get('version_number')}."
            )
        return pkg

    def refresh_package(
        self,
        *,
        owner_id: str,
        package_id: str,
        refresh_reason: str = "Explicit researcher context refresh",
        analysis_report_refs: list[dict[str, Any]] | None = None,
        gap_report_ref: dict[str, Any] | None = None,
        supporting_evidence: list[dict[str, Any]] | None = None,
        contradicting_evidence: list[dict[str, Any]] | None = None,
        citations: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        current = self.repo.get_context_package(owner_id, package_id)
        prev_payload = dict((current.get("active_version") or {}).get("payload") or {})
        new_payload = self._build_immutable_payload(
            owner_id=owner_id,
            project_id=current["project_id"],
            selected_gap_id=current.get("selected_gap_id"),
            paper_ids=prev_payload.get("source_paper_ids") or [],
            document_ids=prev_payload.get("document_ids") or [],
            file_hashes=prev_payload.get("file_hashes") or [],
            analysis_report_refs=(
                analysis_report_refs
                if analysis_report_refs is not None
                else (prev_payload.get("analysis_report_refs") or [])
            ),
            gap_report_ref=(
                gap_report_ref if gap_report_ref is not None else prev_payload.get("gap_report_ref")
            ),
            supporting_evidence=(
                supporting_evidence
                if supporting_evidence is not None
                else (prev_payload.get("supporting_evidence") or [])
            ),
            contradicting_evidence=(
                contradicting_evidence
                if contradicting_evidence is not None
                else (prev_payload.get("contradicting_evidence") or [])
            ),
            citations=(citations if citations is not None else (prev_payload.get("citations") or [])),
            doi_or_url_refs=prev_payload.get("doi_or_url_refs") or [],
            page_references=prev_payload.get("page_references") or [],
            model_provenance=prev_payload.get("model_provenance") or [],
            research_configuration=prev_payload.get("research_configuration") or {},
        )
        return self.repo.refresh_context_package(
            owner_id,
            package_id,
            payload=new_payload,
            selected_gap_id=current.get("selected_gap_id"),
            refresh_reason=refresh_reason,
        )
