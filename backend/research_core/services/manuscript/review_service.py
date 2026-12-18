"""Manuscript Review, Human-in-the-Loop Suggestion Approval & Status Gate Service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.services.manuscript.schemas import ManuscriptReviewActionInput, SectionPatchInput
from research_core.services.manuscript.versioning_service import ManuscriptVersioningService


class ManuscriptReviewService:
    """Enforces human-in-the-loop section edits, suggestion review, and explicit manuscript approval."""

    def __init__(self, repository: Any, versioning: ManuscriptVersioningService) -> None:
        self._repo = repository
        self._versioning = versioning

    def patch_section(
        self,
        *,
        owner_id: str,
        manuscript_id: str,
        section_id: str,
        patch: SectionPatchInput,
        actor: str = "researcher",
    ) -> dict[str, Any]:
        existing = self._repo.get_section(owner_id, manuscript_id, section_id)
        if existing is None:
            raise AnalysisNotFoundError(f"Section '{section_id}' not found.")

        updates: dict[str, Any] = {}
        if patch.heading is not None:
            updates["heading"] = patch.heading

        if patch.suggestion_action == "accept":
            pending = existing.get("pending_suggestion")
            if not pending:
                raise ResearchInputValidationError("No pending AI suggestion exists on this section.")
            if (
                existing.get("content")
                and not existing.get("ai_generated")
                and not patch.confirm_replace_researcher_text
            ):
                raise ResearchInputValidationError(
                    "Section contains researcher-written text; set confirm_replace_researcher_text=True to accept replacement."
                )
            updates["content"] = pending
            updates["pending_suggestion"] = None
            updates["status"] = "review_required"
            updates["ai_generated"] = True
        elif patch.suggestion_action == "reject":
            updates["pending_suggestion"] = None
            updates["suggestion_metadata"] = {
                **(existing.get("suggestion_metadata") or {}),
                "last_rejected_at": datetime.now(timezone.utc).isoformat(),
            }

        if patch.content is not None:
            if (
                existing.get("content")
                and not existing.get("ai_generated")
                and actor != "researcher"
                and not patch.confirm_replace_researcher_text
            ):
                raise ResearchInputValidationError(
                    "Cannot overwrite researcher-written text without explicit confirmation."
                )
            updates["content"] = patch.content
            if actor == "researcher":
                updates["ai_generated"] = False
                if patch.status is None:
                    updates["status"] = "drafted"

        if patch.status is not None:
            updates["status"] = patch.status

        if patch.reviewer_comment:
            comments = list(existing.get("reviewer_comments") or [])
            comments.append(
                {
                    "author": actor,
                    "comment": patch.reviewer_comment.strip(),
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            updates["reviewer_comments"] = comments

        updated = self._repo.update_section(owner_id, manuscript_id, section_id, updates, actor=actor)
        if updated is None:
            raise AnalysisNotFoundError(f"Section '{section_id}' not found.")
        return updated

    def approve_manuscript(
        self,
        *,
        owner_id: str,
        manuscript_id: str,
        action: ManuscriptReviewActionInput,
        current_evidence_digest: str,
        approver: str,
    ) -> dict[str, Any]:
        ms = self._repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        sections = self._repo.list_sections(owner_id, manuscript_id)
        if not sections or not any((s.get("content") or "").strip() for s in sections):
            raise ResearchInputValidationError("Cannot approve an empty manuscript without drafted sections.")

        stale = self._versioning.check_evidence_staleness(manuscript=ms, current_digest=current_evidence_digest)
        if stale["is_outdated"] and not action.confirm_outdated_evidence:
            raise ResearchInputValidationError(
                "Project evidence changed after manuscript generation; refresh evidence or pass confirm_outdated_evidence=True."
            )

        claims = self._repo.list_manuscript_claims(owner_id, manuscript_id)
        unsupported = [c for c in claims if c["validation_status"] in {"unsupported", "conflicting_evidence"}]
        if unsupported:
            raise ResearchInputValidationError(
                f"Cannot approve manuscript with {len(unsupported)} unsupported or conflicting claim(s); resolve or edit flagged claims first."
            )

        updated_ms = self._repo.update_manuscript(owner_id, manuscript_id, {"status": "approved"}) or ms
        citations = self._repo.list_citations(owner_id, manuscript_id)
        artifacts = self._repo.list_manuscript_artifacts(owner_id, manuscript_id)
        version = self._versioning.create_snapshot(
            owner_id=owner_id,
            manuscript=updated_ms,
            sections=sections,
            citations=citations,
            artifacts=artifacts,
            change_summary=action.change_summary or "Researcher approved manuscript version",
            created_by=approver,
        )
        return {
            "manuscript": self._repo.get_manuscript(owner_id, manuscript_id),
            "approved_version": version,
        }

    def reject_manuscript(
        self,
        *,
        owner_id: str,
        manuscript_id: str,
        action: ManuscriptReviewActionInput,
        reviewer: str,
    ) -> dict[str, Any]:
        ms = self._repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        # Do not delete prior approved ManuscriptVersion rows; transition working status to review_required.
        updated = self._repo.update_manuscript(owner_id, manuscript_id, {"status": "review_required"})
        sections = self._repo.list_sections(owner_id, manuscript_id)
        if action.comment and sections:
            first_sec = sections[0]
            comments = list(first_sec.get("reviewer_comments") or [])
            comments.append(
                {
                    "author": reviewer,
                    "comment": f"[MANUSCRIPT REVIEW REJECTION] {action.comment.strip()}",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            self._repo.update_section(
                owner_id, manuscript_id, first_sec["section_id"], {"reviewer_comments": comments}, actor=reviewer
            )
        return {"manuscript": updated, "comment": action.comment}
