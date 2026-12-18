"""Owner-scoped FastAPI endpoints for Interactive Research Gap Investigation & Lifecycle."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from adapters.persistence.postgres_chat import PostgresResearchChatRepository
from adapters.persistence.postgres_gap_investigation import PostgresGapInvestigationRepository
from api.client_identity import required_client_id
from research_core.config import PlatformSettings
from research_core.exceptions import (
    AnalysisNotFoundError,
    AnalysisParsingError,
    ResearchCoreError,
    ResearchInputValidationError,
)
from research_core.ownership import OwnershipViolationError
from research_core.providers.llm.gemini import GeminiProvider
from research_core.schemas.gap_investigation import (
    GapDecisionRequest,
    GapDevelopHypothesesRequest,
    GapEditProposalRequest,
    GapFinalizeRequest,
    GapSplitProposalRequest,
    GapStartInvestigationRequest,
    GapSyncItem,
    GapVerificationRunRequest,
    RelatedGapProposalRequest,
)
from research_core.services.gap_investigation.service import GapInvestigationService

router = APIRouter()


class GapSyncRequest(BaseModel):
    gaps: list[GapSyncItem] = Field(default_factory=list, max_length=200)


class GapDirectEditRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=400)
    description: str | None = Field(default=None, min_length=1, max_length=12000)
    research_question: str | None = Field(default=None, max_length=4000)
    primary_dimension: str | None = Field(default=None, max_length=100)
    known_limitations: list[str] | None = None
    unresolved_assumptions: list[str] | None = None
    change_reason: str = Field(default="Researcher updated gap", max_length=2000)


def _repo() -> PostgresGapInvestigationRepository:
    return PostgresGapInvestigationRepository()


def _llm_provider() -> GeminiProvider:
    llm = PlatformSettings.from_env().llm
    return GeminiProvider(
        model=llm.gemini_model,
        fallback_model=llm.gemini_fallback_model,
        max_retries=llm.max_retries,
        request_interval=llm.min_request_interval,
    )


def _service(*, with_llm: bool = True) -> GapInvestigationService:
    return GapInvestigationService(
        repository=_repo(),
        provider=_llm_provider() if with_llm else None,
    )


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, AnalysisNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, OwnershipViolationError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ResearchInputValidationError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, (AnalysisParsingError, ResearchCoreError)):
        return HTTPException(status_code=502, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


def extract_gap_sync_items(report_payload: dict[str, Any] | None, source_gap_report_id: str | None = None) -> list[dict[str, Any]]:
    """Normalize discovered gaps from a SinglePaperGapReport/CrossPaperGapReport JSON structure."""
    if not isinstance(report_payload, dict):
        return []
    raw_report = report_payload.get("report") if isinstance(report_payload.get("report"), dict) else report_payload
    if not isinstance(raw_report, dict):
        return []
    source_paper_ids = list(report_payload.get("source_paper_ids") or raw_report.get("source_paper_ids") or [])
    collected: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def _add(item: Any, idx: int, fallback_prefix: str) -> None:
        if not isinstance(item, dict):
            return
        title = str(item.get("gap_title") or item.get("title") or "").strip()
        desc = str(item.get("gap_description") or item.get("description") or "").strip()
        if not title and not desc:
            return
        ext_key = str(item.get("gap_id") or f"{fallback_prefix}-{idx}").strip()[:200]
        if ext_key in seen_keys:
            return
        seen_keys.add(ext_key)
        collected.append(
            {
                "external_gap_key": ext_key,
                "source_gap_report_id": source_gap_report_id,
                "title": title or ext_key,
                "description": desc or title,
                "research_question": str(item.get("research_question") or ""),
                "primary_dimension": str(item.get("primary_dimension") or (item.get("dimensions_involved") or ["general"])[0]),
                "gap_origin": str(item.get("gap_origin") or "discovered"),
                "confidence": str(item.get("confidence") or "medium"),
                "why_it_matters": str(item.get("why_it_matters") or item.get("relationship_observed") or ""),
                "originating_papers": list(item.get("supporting_papers") or []),
                "source_paper_ids": source_paper_ids,
                "evidence_summary": list(item.get("evidence") or []),
                "known_limitations": [],
                "unresolved_assumptions": [],
            }
        )

    for idx, g in enumerate(raw_report.get("potential_research_gaps") or [], start=1):
        _add(g, idx, "GAP")
    for idx, g in enumerate(raw_report.get("multi_dimensional_gaps") or [], start=1):
        _add(g, idx, "MULTI-GAP")
    for dim in raw_report.get("dimension_wise_analysis") or []:
        if isinstance(dim, dict):
            for idx, g in enumerate(dim.get("gaps") or [], start=1):
                _add(g, idx, f"DIM-{dim.get('dimension', 'G')}")
    return collected


@router.post("/projects/{project_ref}/gaps/sync")
def sync_project_gaps(
    project_ref: str,
    body: GapSyncRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        items = _repo().sync_discovered_gaps(
            owner_id,
            project_ref,
            [item.model_dump() for item in body.gaps],
        )
        return {"items": items}
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.get("/projects/{project_ref}/gaps")
def list_project_gaps(
    project_ref: str,
    status: str | None = Query(default=None),
    dimension: str | None = Query(default=None),
    include_discarded: bool = Query(default=False),
    search: str | None = Query(default=None),
    sort_by: str = Query(default="updated_at"),
    owner_id: str = Depends(required_client_id),
):
    try:
        repo = _repo()
        items = repo.list_project_gaps(
            owner_id,
            project_ref,
            status_filter=status,
            dimension=dimension,
            include_discarded=include_discarded,
            search=search,
            sort_by=sort_by,
        )
        all_items = repo.list_project_gaps(owner_id, project_ref, include_discarded=True)
        counts: dict[str, int] = {}
        for g in all_items:
            counts[g["status"]] = counts.get(g["status"], 0) + 1
        return {"items": items, "counts_by_status": counts}
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.get("/gaps/{gap_id}")
def get_gap_detail(gap_id: str, owner_id: str = Depends(required_client_id)):
    try:
        return _repo().get_gap_detail(owner_id, gap_id)
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/investigate")
def start_gap_investigation(
    gap_id: str,
    body: GapStartInvestigationRequest | None = None,
    owner_id: str = Depends(required_client_id),
):
    req = body or GapStartInvestigationRequest()
    try:
        return _repo().start_or_restore_investigation(
            owner_id,
            gap_id,
            force_new_conversation=req.force_new_conversation,
            web_search_enabled=req.web_search_enabled,
            title=req.title,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/verify")
def verify_gap_interactive(
    gap_id: str,
    body: GapVerificationRunRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        svc = _service(with_llm=True)
        res = svc.run_verification(
            owner_id,
            gap_id,
            mode=body.mode,
            search_queries=body.search_queries,
            focus_contradictions=body.focus_contradictions,
            max_literature_results=body.max_literature_results,
            max_web_results=body.max_web_results,
        )
        # Record a verification summary card in the gap conversation if supplied
        conv_id = body.conversation_id or res["gap"].get("primary_conversation_id")
        if conv_id and res.get("verification_report"):
            vr = res["verification_report"]
            PostgresResearchChatRepository().save_message(
                conv_id,
                "assistant",
                f"Verification ({body.mode}) completed: **{vr['verification_status'].replace('_', ' ')}**\n\n"
                f"{vr['summary']}\n\n"
                f"- Supporting evidence: {vr['supporting_count']}\n"
                f"- Contradicting / potentially solved: {vr['contradicting_count'] + vr['potentially_solved_count']}",
                status="completed",
                metadata={
                    "kind": "gap_verification_result",
                    "research_gap_id": gap_id,
                    "verification_report_id": vr["id"],
                    "verification_mode": body.mode,
                },
            )
        return res
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/edit")
def edit_gap_directly(
    gap_id: str,
    body: GapDirectEditRequest,
    owner_id: str = Depends(required_client_id),
):
    """Apply an explicit researcher-confirmed edit creating a new immutable gap version."""
    try:
        return _repo().apply_gap_edit(
            owner_id,
            gap_id,
            title=body.title,
            description=body.description,
            research_question=body.research_question,
            primary_dimension=body.primary_dimension,
            known_limitations=body.known_limitations,
            unresolved_assumptions=body.unresolved_assumptions,
            change_reason=body.change_reason,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/proposals/edit")
def propose_gap_edit(
    gap_id: str,
    body: GapEditProposalRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        svc = _service(with_llm=body.use_llm)
        return svc.propose_edit(
            owner_id,
            gap_id,
            proposed_title=body.proposed_title,
            proposed_description=body.proposed_description,
            proposed_research_question=body.proposed_research_question,
            proposed_primary_dimension=body.proposed_primary_dimension,
            proposed_limitations=body.proposed_limitations,
            proposed_assumptions=body.proposed_assumptions,
            rationale=body.rationale,
            use_llm=body.use_llm,
            instruction=body.instruction,
            conversation_id=body.conversation_id,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/proposals/split")
def propose_gap_split(
    gap_id: str,
    body: GapSplitProposalRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        svc = _service(with_llm=body.use_llm or not body.children)
        return svc.propose_split(
            owner_id,
            gap_id,
            children=[c.model_dump() for c in body.children],
            rationale=body.rationale,
            use_llm=body.use_llm,
            conversation_id=body.conversation_id,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/projects/{project_ref}/gaps/proposals/related")
def propose_related_gap(
    project_ref: str,
    body: RelatedGapProposalRequest,
    source_gap_id: str | None = Query(default=None),
    owner_id: str = Depends(required_client_id),
):
    try:
        svc = _service(with_llm=body.use_llm)
        return svc.propose_related_gap(
            owner_id,
            project_ref,
            source_gap_id=source_gap_id,
            title=body.title,
            description=body.description,
            research_question=body.research_question,
            primary_dimension=body.primary_dimension,
            relationship_type=body.relationship_type,
            rationale=body.rationale,
            use_llm=body.use_llm,
            prompt_hint=body.prompt_hint,
            conversation_id=body.conversation_id,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gap-proposals/{proposal_id}/approve")
def approve_gap_proposal(proposal_id: str, owner_id: str = Depends(required_client_id)):
    try:
        return _service(with_llm=False).approve_proposal(owner_id, proposal_id)
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gap-proposals/{proposal_id}/reject")
def reject_gap_proposal(
    proposal_id: str,
    body: GapDecisionRequest | None = None,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _repo().reject_proposal(owner_id, proposal_id, reason=(body.reason if body else ""))
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/defer")
def defer_gap(
    gap_id: str,
    body: GapDecisionRequest | None = None,
    owner_id: str = Depends(required_client_id),
):
    req = body or GapDecisionRequest()
    try:
        return _repo().defer_gap(owner_id, gap_id, reason=req.reason, notes=req.notes)
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/reopen")
def reopen_gap(
    gap_id: str,
    body: GapDecisionRequest | None = None,
    owner_id: str = Depends(required_client_id),
):
    req = body or GapDecisionRequest()
    try:
        return _repo().reopen_gap(owner_id, gap_id, reason=req.reason)
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/reject")
def reject_gap(
    gap_id: str,
    body: GapDecisionRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _repo().reject_gap(owner_id, gap_id, reason=body.reason, notes=body.notes)
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/discard")
def discard_gap(
    gap_id: str,
    body: GapDecisionRequest | None = None,
    owner_id: str = Depends(required_client_id),
):
    req = body or GapDecisionRequest()
    try:
        return _repo().discard_gap(owner_id, gap_id, reason=req.reason, notes=req.notes)
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/restore")
def restore_gap(
    gap_id: str,
    body: GapDecisionRequest | None = None,
    owner_id: str = Depends(required_client_id),
):
    req = body or GapDecisionRequest()
    try:
        return _repo().restore_gap(owner_id, gap_id, reason=req.reason)
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/finalize")
def finalize_gap(
    gap_id: str,
    body: GapFinalizeRequest,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _repo().finalize_gap(
            owner_id,
            gap_id,
            title=body.title,
            description=body.description,
            research_question=body.research_question,
            known_limitations=body.known_limitations,
            unresolved_assumptions=body.unresolved_assumptions,
            final_notes=body.final_notes,
            confirmed=body.confirmed,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.post("/gaps/{gap_id}/develop")
def proceed_with_research_development(
    gap_id: str,
    body: GapDevelopHypothesesRequest | None = None,
    owner_id: str = Depends(required_client_id),
):
    req = body or GapDevelopHypothesesRequest()
    try:
        svc = _service(with_llm=req.use_llm and not req.manual_hypothesis)
        return svc.proceed_to_hypothesis_development(
            owner_id,
            gap_id,
            count=req.count,
            use_llm=req.use_llm,
            manual_hypothesis=req.manual_hypothesis,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
