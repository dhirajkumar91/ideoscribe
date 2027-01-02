"""Immutable Manuscript Versioning, Diff Comparison & Staleness Detection."""

from __future__ import annotations

import difflib
from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError


def build_structured_content(
    manuscript: dict[str, Any],
    sections: list[dict[str, Any]],
    citations: list[dict[str, Any]],
    artifacts: list[dict[str, Any]],
) -> dict[str, Any]:
    """The renderable content of a manuscript: stored in versions, also used for draft downloads."""
    return {
        "abstract": manuscript.get("abstract") or "",
        "keywords": list((manuscript.get("generation_state") or {}).get("keywords") or []),
        # Gap-to-Paper extras: figure/table specs and the author block are part of the immutable version.
        "visuals": list((manuscript.get("generation_state") or {}).get("visuals") or []),
        "authors": ((manuscript.get("generation_state") or {}).get("settings") or {}).get("authors") or "",
        "affiliation": ((manuscript.get("generation_state") or {}).get("settings") or {}).get("affiliation") or "",
        "manuscript_type": manuscript.get("manuscript_type") or "",
        "citation_style": manuscript.get("citation_style") or "IEEE",
        "sections": [
            {
                "section_id": s["section_id"],
                "section_type": s["section_type"],
                "heading": s["heading"],
                "sort_order": s["sort_order"],
                "content": s["content"],
                "status": s["status"],
                "version": s["version"],
                "ai_generated": s["ai_generated"],
                "evidence_references": s["evidence_references"],
                "citation_references": s["citation_references"],
            }
            for s in sections
        ],
        "citations": citations,
        "artifacts": [
            {
                "id": a["id"],
                "artifact_kind": a["artifact_kind"],
                "title": a["title"],
                "caption": a["caption"],
                "rendered_markdown": a["rendered_markdown"],
                "rendered_latex": a["rendered_latex"],
                "source_artifact_ids": a["source_artifact_ids"],
                "checksum": a["checksum"],
                "storage_uri": a["storage_uri"],
            }
            for a in artifacts
        ],
    }


class ManuscriptVersioningService:
    """Handles immutable manuscript snapshots, diffs, restores, and evidence staleness checks."""

    def __init__(self, repository: Any) -> None:
        self._repo = repository

    def create_snapshot(
        self,
        *,
        owner_id: str,
        manuscript: dict[str, Any],
        sections: list[dict[str, Any]],
        citations: list[dict[str, Any]],
        artifacts: list[dict[str, Any]],
        change_summary: str,
        created_by: str,
    ) -> dict[str, Any]:
        structured = build_structured_content(manuscript, sections, citations, artifacts)
        source_snapshot = {
            "evidence_snapshot_digest": manuscript.get("evidence_snapshot_digest") or "",
            "evidence_snapshot": manuscript.get("evidence_snapshot") or {},
        }
        return self._repo.create_manuscript_version(
            owner_id=owner_id,
            manuscript_id=manuscript["id"],
            title=manuscript["title"],
            status_at_snapshot=manuscript["status"],
            structured_content=structured,
            source_snapshot=source_snapshot,
            generation_metadata={"snapshot_section_count": len(sections)},
            change_summary=change_summary or "Manuscript version snapshot",
            created_by=created_by,
        )

    def compare_versions(
        self,
        *,
        owner_id: str,
        manuscript_id: str,
        base_version_id: str,
        target_version_id: str,
    ) -> dict[str, Any]:
        base = self._repo.get_manuscript_version(owner_id, manuscript_id, base_version_id)
        target = self._repo.get_manuscript_version(owner_id, manuscript_id, target_version_id)
        if base is None or target is None:
            raise AnalysisNotFoundError("One or both requested manuscript versions were not found.")

        base_secs = {s["section_type"]: s for s in (base["structured_content"].get("sections") or [])}
        target_secs = {s["section_type"]: s for s in (target["structured_content"].get("sections") or [])}
        all_types = list(dict.fromkeys(list(base_secs.keys()) + list(target_secs.keys())))
        section_diffs: list[dict[str, Any]] = []
        for stype in all_types:
            b = base_secs.get(stype)
            t = target_secs.get(stype)
            b_text = (b or {}).get("content") or ""
            t_text = (t or {}).get("content") or ""
            if b is None:
                change = "added"
            elif t is None:
                change = "removed"
            elif b_text != t_text or b.get("heading") != t.get("heading"):
                change = "modified"
            else:
                change = "unchanged"
            diff_lines = list(
                difflib.unified_diff(
                    b_text.splitlines(),
                    t_text.splitlines(),
                    fromfile=f"v{base['version_number']}/{stype}",
                    tofile=f"v{target['version_number']}/{stype}",
                    lineterm="",
                )
            )
            section_diffs.append(
                {
                    "section_type": stype,
                    "heading": (t or b or {}).get("heading") or stype,
                    "change_type": change,
                    "unified_diff": diff_lines,
                }
            )
        return {
            "manuscript_id": manuscript_id,
            "base_version": {"id": base["id"], "version_number": base["version_number"]},
            "target_version": {"id": target["id"], "version_number": target["version_number"]},
            "evidence_changed": (
                base["source_snapshot"].get("evidence_snapshot_digest")
                != target["source_snapshot"].get("evidence_snapshot_digest")
            ),
            "section_diffs": section_diffs,
        }

    def restore_as_new_version(
        self,
        *,
        owner_id: str,
        manuscript_id: str,
        version_id: str,
        restored_by: str,
    ) -> dict[str, Any]:
        ms = self._repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        target = self._repo.get_manuscript_version(owner_id, manuscript_id, version_id)
        if target is None:
            raise AnalysisNotFoundError(f"Manuscript version '{version_id}' not found.")

        sections_data = target["structured_content"].get("sections") or []
        if not sections_data:
            raise ResearchInputValidationError("Version snapshot has no sections to restore.")
        restored_secs = self._repo.replace_outline_sections(owner_id, manuscript_id, sections_data)
        self._repo.update_manuscript(
            owner_id,
            manuscript_id,
            {
                "title": target["title"],
                "abstract": target["structured_content"].get("abstract") or "",
                "status": "review_required",
            },
        )
        updated_ms = self._repo.get_manuscript(owner_id, manuscript_id) or ms
        citations = self._repo.list_citations(owner_id, manuscript_id)
        artifacts = self._repo.list_manuscript_artifacts(owner_id, manuscript_id)
        return self.create_snapshot(
            owner_id=owner_id,
            manuscript=updated_ms,
            sections=restored_secs,
            citations=citations,
            artifacts=artifacts,
            change_summary=f"Restored from version v{target['version_number']}",
            created_by=restored_by,
        )

    def check_evidence_staleness(self, *, manuscript: dict[str, Any], current_digest: str) -> dict[str, Any]:
        recorded = manuscript.get("evidence_snapshot_digest") or ""
        outdated = bool(recorded and current_digest and recorded != current_digest)
        return {
            "is_outdated": outdated,
            "manuscript_evidence_digest": recorded,
            "current_project_evidence_digest": current_digest,
            "message": (
                "Project research evidence has changed since this manuscript snapshot was generated; review and refresh evidence."
                if outdated
                else "Manuscript evidence snapshot is up to date."
            ),
        }
