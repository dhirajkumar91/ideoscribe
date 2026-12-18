"""High-level Research Gap Investigation orchestration service."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from adapters.persistence.postgres_gap_investigation import PostgresGapInvestigationRepository
from adapters.persistence.postgres_lifecycle import PostgresLifecycleRepository
from research_core.exceptions import AnalysisParsingError, ResearchInputValidationError
from research_core.ownership import OwnershipContext
from research_core.providers.llm.base import LLMProvider
from research_core.schemas.lifecycle import GapVerificationReportData
from research_core.services.gap_investigation.verification_modes import GapVerificationModesService
from research_core.services.hypothesis import HypothesisService
from research_core.utils.json_parser import parse_json_response


class _LLMEditDraft(BaseModel):
    proposed_title: str
    proposed_description: str
    proposed_research_question: str = ""
    proposed_primary_dimension: str = "general"
    proposed_limitations: list[str] = Field(default_factory=list)
    proposed_assumptions: list[str] = Field(default_factory=list)
    rationale: str = ""


class _LLMSplitChildDraft(BaseModel):
    title: str
    description: str
    research_question: str = ""
    primary_dimension: str = "general"


class _LLMSplitDraft(BaseModel):
    rationale: str = ""
    children: list[_LLMSplitChildDraft] = Field(min_length=2, max_length=5)


class _LLMRelatedGapDraft(BaseModel):
    title: str
    description: str
    research_question: str = ""
    primary_dimension: str = "general"
    rationale: str = ""


class GapInvestigationService:
    """Coordinates interactive gap verification, refinement proposals, finalization, and Phase 1 handoff."""

    def __init__(
        self,
        *,
        repository: PostgresGapInvestigationRepository | None = None,
        lifecycle_repository: PostgresLifecycleRepository | None = None,
        provider: LLMProvider | None = None,
        verification_modes: GapVerificationModesService | None = None,
    ) -> None:
        self.repo = repository or PostgresGapInvestigationRepository()
        self.lifecycle_repo = lifecycle_repository or PostgresLifecycleRepository()
        self.provider = provider
        self.verification_modes = verification_modes or GapVerificationModesService(provider)

    def run_verification(
        self,
        owner_id: str,
        gap_id: str,
        *,
        mode: str = "combined",
        search_queries: list[str] | None = None,
        focus_contradictions: bool = True,
        max_literature_results: int = 6,
        max_web_results: int = 5,
    ) -> dict[str, Any]:
        gap = self.repo.get_gap_detail(owner_id, gap_id)
        prev_status = self.repo.set_verification_in_progress(owner_id, gap_id)
        ctx = OwnershipContext(owner_id=owner_id, project_id=gap["project_id"], scope="project")
        try:
            report_payload = self.verification_modes.verify(
                gap,
                mode=mode,
                owner_id=owner_id,
                ownership_context=ctx,
                search_queries=search_queries,
                focus_contradictions=focus_contradictions,
                max_literature_results=max_literature_results,
                max_web_results=max_web_results,
            )
            return self.repo.save_verification_result(
                owner_id,
                gap_id,
                report_payload,
                mode=mode,
                previous_status_before_run=prev_status,
            )
        except Exception:
            # Restore previous non-in-progress state if verification aborts
            try:
                if prev_status in {"identified", "selected", "under_investigation", "verification_completed", "refinement_pending"}:
                    self.repo.reopen_gap(owner_id, gap_id, reason="Verification interrupted; restored to active investigation")
            except Exception:
                pass
            raise

    def propose_edit(
        self,
        owner_id: str,
        gap_id: str,
        *,
        proposed_title: str | None = None,
        proposed_description: str | None = None,
        proposed_research_question: str | None = None,
        proposed_primary_dimension: str | None = None,
        proposed_limitations: list[str] | None = None,
        proposed_assumptions: list[str] | None = None,
        rationale: str = "",
        use_llm: bool = False,
        instruction: str = "",
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        gap = self.repo.get_gap_detail(owner_id, gap_id)
        if use_llm:
            if self.provider is None:
                raise ResearchInputValidationError("LLM provider is required to generate an edit proposal.")
            schema = _LLMEditDraft.model_json_schema()
            latest_ver = gap["verification_reports"][0] if gap.get("verification_reports") else None
            prompt = (
                "Propose a refined, clearer, narrower research gap formulation based on current evidence and verification findings.\n"
                f"USER INSTRUCTION: {instruction or 'Refine clarity, scope, and research question precision.'}\n"
                f"CURRENT GAP:\n{json.dumps({'title': gap['title'], 'description': gap['description'], 'research_question': gap['research_question'], 'primary_dimension': gap['primary_dimension'], 'known_limitations': gap['known_limitations'], 'unresolved_assumptions': gap['unresolved_assumptions']}, ensure_ascii=False, indent=2)}\n"
                f"LATEST VERIFICATION:\n{json.dumps(latest_ver, ensure_ascii=False, default=str)[:3000]}\n"
                "Return one JSON object matching:\n" + json.dumps(schema, ensure_ascii=False, indent=2)
            )
            raw = self.provider.generate(prompt, temperature=0.2, response_mime_type="application/json", response_schema=_LLMEditDraft)
            try:
                draft = _LLMEditDraft.model_validate(parse_json_response(raw.text))
            except (AnalysisParsingError, ValidationError) as exc:
                raise AnalysisParsingError(f"Failed to parse LLM edit proposal: {exc}") from exc
            payload = {
                "before": {
                    "title": gap["title"],
                    "description": gap["description"],
                    "research_question": gap["research_question"],
                    "primary_dimension": gap["primary_dimension"],
                    "known_limitations": gap["known_limitations"],
                    "unresolved_assumptions": gap["unresolved_assumptions"],
                },
                "after": {
                    "title": draft.proposed_title,
                    "description": draft.proposed_description,
                    "research_question": draft.proposed_research_question,
                    "primary_dimension": draft.proposed_primary_dimension,
                    "known_limitations": draft.proposed_limitations,
                    "unresolved_assumptions": draft.proposed_assumptions,
                },
            }
            rationale_text = draft.rationale or rationale or "LLM-suggested scope refinement"
            proposed_by = "assistant"
        else:
            payload = {
                "before": {
                    "title": gap["title"],
                    "description": gap["description"],
                    "research_question": gap["research_question"],
                    "primary_dimension": gap["primary_dimension"],
                    "known_limitations": gap["known_limitations"],
                    "unresolved_assumptions": gap["unresolved_assumptions"],
                },
                "after": {
                    "title": proposed_title or gap["title"],
                    "description": proposed_description or gap["description"],
                    "research_question": proposed_research_question if proposed_research_question is not None else gap["research_question"],
                    "primary_dimension": proposed_primary_dimension or gap["primary_dimension"],
                    "known_limitations": proposed_limitations if proposed_limitations is not None else gap["known_limitations"],
                    "unresolved_assumptions": proposed_assumptions if proposed_assumptions is not None else gap["unresolved_assumptions"],
                },
            }
            rationale_text = rationale or "Proposed gap edit"
            proposed_by = owner_id

        return self.repo.create_proposal(
            owner_id,
            gap_id,
            gap["project_id"],
            proposal_type="edit",
            payload=payload,
            rationale=rationale_text,
            proposed_by=proposed_by,
            conversation_id=conversation_id,
        )

    def propose_split(
        self,
        owner_id: str,
        gap_id: str,
        *,
        children: list[dict[str, Any]] | None = None,
        rationale: str = "",
        use_llm: bool = False,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        gap = self.repo.get_gap_detail(owner_id, gap_id)
        if use_llm or not children:
            if self.provider is None:
                raise ResearchInputValidationError("Provide at least 2 child gaps or an LLM provider to propose a split.")
            schema = _LLMSplitDraft.model_json_schema()
            prompt = (
                "Analyze this research gap and split it into 2 to 4 independent, non-overlapping research sub-gaps.\n"
                f"PARENT GAP:\nTitle: {gap['title']}\nDescription: {gap['description']}\n"
                "Return one JSON object matching:\n" + json.dumps(schema, ensure_ascii=False, indent=2)
            )
            raw = self.provider.generate(prompt, temperature=0.2, response_mime_type="application/json", response_schema=_LLMSplitDraft)
            try:
                draft = _LLMSplitDraft.model_validate(parse_json_response(raw.text))
            except (AnalysisParsingError, ValidationError) as exc:
                raise AnalysisParsingError(f"Failed to parse LLM split proposal: {exc}") from exc
            children_payload = [c.model_dump() for c in draft.children]
            rationale_text = draft.rationale or rationale or "Split multi-faceted gap into focused problems"
            proposed_by = "assistant"
        else:
            if len(children) < 2:
                raise ResearchInputValidationError("Splitting a gap requires at least two child gaps.")
            children_payload = children
            rationale_text = rationale or "Researcher split proposal"
            proposed_by = owner_id

        return self.repo.create_proposal(
            owner_id,
            gap_id,
            gap["project_id"],
            proposal_type="split",
            payload={"parent_gap_id": gap["id"], "parent_title": gap["title"], "children": children_payload},
            rationale=rationale_text,
            proposed_by=proposed_by,
            conversation_id=conversation_id,
        )

    def propose_related_gap(
        self,
        owner_id: str,
        project_ref: str,
        *,
        source_gap_id: str | None = None,
        title: str = "",
        description: str = "",
        research_question: str = "",
        primary_dimension: str = "general",
        relationship_type: str = "related_to",
        rationale: str = "",
        use_llm: bool = False,
        prompt_hint: str = "",
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        project = self.repo.resolve_project(owner_id, project_ref)
        parent = self.repo.get_gap_detail(owner_id, source_gap_id) if source_gap_id else None
        if use_llm:
            if self.provider is None:
                raise ResearchInputValidationError("LLM provider is required to draft a related gap proposal.")
            schema = _LLMRelatedGapDraft.model_json_schema()
            prompt = (
                "Propose one well-scoped related research gap emerging from the investigation.\n"
                f"HINT: {prompt_hint or 'Identify an orthogonal gap discovered while investigating the active gap.'}\n"
                f"SOURCE GAP: {json.dumps({'title': parent['title'], 'description': parent['description']} if parent else {}, ensure_ascii=False)}\n"
                "Return one JSON object matching:\n" + json.dumps(schema, ensure_ascii=False, indent=2)
            )
            raw = self.provider.generate(prompt, temperature=0.2, response_mime_type="application/json", response_schema=_LLMRelatedGapDraft)
            try:
                draft = _LLMRelatedGapDraft.model_validate(parse_json_response(raw.text))
            except (AnalysisParsingError, ValidationError) as exc:
                raise AnalysisParsingError(f"Failed to parse related-gap proposal: {exc}") from exc
            payload = {
                "title": draft.title,
                "description": draft.description,
                "research_question": draft.research_question,
                "primary_dimension": draft.primary_dimension,
                "relationship_type": relationship_type,
                "source_gap_id": source_gap_id,
            }
            rationale_text = draft.rationale or rationale or "LLM-proposed related gap"
            proposed_by = "assistant"
        else:
            if not title.strip() or not description.strip():
                raise ResearchInputValidationError("Related gap title and description are required.")
            payload = {
                "title": title.strip(),
                "description": description.strip(),
                "research_question": research_question.strip(),
                "primary_dimension": primary_dimension.strip() or "general",
                "relationship_type": relationship_type,
                "source_gap_id": source_gap_id,
            }
            rationale_text = rationale or "Proposed related gap"
            proposed_by = owner_id

        return self.repo.create_proposal(
            owner_id,
            source_gap_id,
            project["id"],
            proposal_type="related_gap",
            payload=payload,
            rationale=rationale_text,
            proposed_by=proposed_by,
            conversation_id=conversation_id,
        )

    def approve_proposal(self, owner_id: str, proposal_id: str) -> dict[str, Any]:
        with self.repo._session_factory() as session:
            from database.models.gap_investigation import GapProposal
            from adapters.persistence.postgres_gap_investigation import _maybe_uuid, _authorize_row

            prop = session.get(GapProposal, _maybe_uuid(proposal_id))
            if prop is None:
                from research_core.exceptions import AnalysisNotFoundError
                raise AnalysisNotFoundError("Gap proposal was not found.")
            _authorize_row(owner_id, prop.owner_id, str(prop.project_id), str(prop.id))
            if prop.status != "pending":
                raise ResearchInputValidationError(f"Proposal has already been resolved as '{prop.status}'.")
            ptype = prop.proposal_type
            payload = prop.proposal_payload or {}
            gap_id = str(prop.research_gap_id) if prop.research_gap_id else None
            project_id = str(prop.project_id)
            rationale = prop.rationale

        if ptype == "edit":
            if not gap_id:
                raise ResearchInputValidationError("Edit proposal is missing target research_gap_id.")
            after = payload.get("after") or payload
            return {
                "proposal_type": "edit",
                "gap": self.repo.apply_gap_edit(
                    owner_id,
                    gap_id,
                    title=after.get("title"),
                    description=after.get("description"),
                    research_question=after.get("research_question"),
                    primary_dimension=after.get("primary_dimension"),
                    known_limitations=after.get("known_limitations"),
                    unresolved_assumptions=after.get("unresolved_assumptions"),
                    change_reason=rationale,
                    proposal_id=proposal_id,
                ),
            }

        if ptype == "split":
            if not gap_id:
                raise ResearchInputValidationError("Split proposal is missing parent research_gap_id.")
            return {
                "proposal_type": "split",
                **self.repo.apply_gap_split(
                    owner_id,
                    gap_id,
                    payload.get("children") or [],
                    rationale=rationale,
                    proposal_id=proposal_id,
                ),
            }

        if ptype == "related_gap":
            created = self.repo.create_related_gap(
                owner_id,
                project_id,
                source_gap_id=payload.get("source_gap_id") or gap_id,
                title=payload.get("title") or "",
                description=payload.get("description") or "",
                research_question=payload.get("research_question") or "",
                primary_dimension=payload.get("primary_dimension") or "general",
                relationship_type=payload.get("relationship_type") or "related_to",
                rationale=rationale,
                proposal_id=proposal_id,
            )
            return {"proposal_type": "related_gap", "gap": created}

        raise ResearchInputValidationError(f"Unsupported proposal_type '{ptype}'.")

    def proceed_to_hypothesis_development(
        self,
        owner_id: str,
        gap_id: str,
        *,
        count: int = 2,
        use_llm: bool = True,
        manual_hypothesis: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Handoff an explicitly finalized gap snapshot into Phase 1 ResearchHypothesis creation."""
        gap = self.repo.assert_finalized_for_development(owner_id, gap_id)
        snap = gap.get("finalized_snapshot")
        if not snap:
            raise ResearchInputValidationError("Finalized gap snapshot is missing.")

        ctx = OwnershipContext(owner_id=owner_id, project_id=gap["project_id"], scope="project")
        hypothesis_svc = HypothesisService(self.provider)
        latest_ver = gap["verification_reports"][0] if gap.get("verification_reports") else None
        ver_model = GapVerificationReportData.model_validate({
            "project_id": gap["project_id"],
            "owner_id": owner_id,
            "gap_id": gap["external_gap_key"],
            "gap_title": snap["title"],
            "gap_description": snap["description"],
            "verification_status": latest_ver["verification_status"] if latest_ver else "inconclusive",
            "novelty_verdict": latest_ver["novelty_verdict"] if latest_ver else "requires_further_verification",
            "summary": latest_ver["summary"] if latest_ver else snap.get("final_notes") or snap["description"],
            "supporting_count": len(snap.get("supporting_evidence") or []),
            "contradicting_count": len(snap.get("contradicting_evidence") or []),
        })

        saved_hypotheses: list[dict[str, Any]] = []
        if manual_hypothesis:
            created = hypothesis_svc.create_hypothesis(
                {
                    **manual_hypothesis,
                    "project_id": gap["project_id"],
                    "source_gap_id": gap["external_gap_key"],
                    "verification_report_id": latest_ver["id"] if latest_ver else None,
                    "research_gap_id": gap["id"],
                    "gap_version_id": snap["gap_version_id"],
                    "finalized_snapshot_id": snap["id"],
                },
                owner_id=owner_id,
                ownership_context=ctx,
            )
            saved_hypotheses.append(self.lifecycle_repo.save_hypothesis(created))
        elif use_llm:
            generated = hypothesis_svc.generate_hypotheses(
                project_id=gap["project_id"],
                owner_id=owner_id,
                source_gap_id=gap["external_gap_key"],
                gap_title=snap["title"],
                gap_description=snap["description"],
                verification_report=ver_model,
                count=count,
                ownership_context=ctx,
            )
            for hyp in generated:
                hyp_with_lineage = hyp.model_copy(
                    update={
                        "research_gap_id": gap["id"],
                        "gap_version_id": snap["gap_version_id"],
                        "finalized_snapshot_id": snap["id"],
                    }
                )
                saved_hypotheses.append(self.lifecycle_repo.save_hypothesis(hyp_with_lineage))

        return {
            "status": "development_initialized",
            "gap_id": gap["id"],
            "finalized_snapshot_id": snap["id"],
            "gap_version_id": snap["gap_version_id"],
            "hypotheses": saved_hypotheses,
            "next_steps": [
                "Review and approve a hypothesis to generate custom/hybrid/pretrained solution designs",
                "Build versioned methodology",
                "Design custom architecture & generate code",
                "Run sandboxed experiments & evaluate results",
                "Generate manuscript linked to finalized gap lineage",
            ],
        }
