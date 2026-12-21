"""PostgreSQL repository for Stage 1-3 AI Research Co-pilot, evidence, and versioned revisions."""

from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select

from adapters.persistence.postgres_gap_development import (
    PostgresGapDevelopmentRepository,
    default_stage_statuses,
)
from adapters.persistence.postgres_lifecycle import (
    _hypothesis_payload,
    _methodology_payload,
    _solution_payload,
)
from database.models.candidate_copilot import (
    CandidateConversation,
    CandidateConversationMessage,
    CandidateEvidenceReference,
    CandidateRevisionProposal,
)
from database.models.gap_development import GapDevelopmentWorkspace
from database.models.research_lifecycle import (
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.session import SessionLocal
from research_core.exceptions import (
    AnalysisNotFoundError,
    ResearchInputValidationError,
    RevisionConflictError,
)
from research_core.services.copilot.context_builder import (
    CandidateContextBuilder,
    CandidateContextBundle,
)
from research_core.services.copilot.revision_engine import (
    RevisionComparisonService,
    build_revision_history_entry,
)
from research_core.services.copilot.schemas import (
    CandidateRevisionProposalData,
    EvidenceCitation,
)

_ALLOWED_ARTIFACT_TYPES = {"hypothesis", "solution_design", "methodology"}


def _uuid(val: str | uuid.UUID) -> uuid.UUID:
    return val if isinstance(val, uuid.UUID) else uuid.UUID(str(val))


def _maybe_uuid(val: str | uuid.UUID | None) -> uuid.UUID | None:
    if val is None or val == "":
        return None
    try:
        return _uuid(val)
    except (ValueError, TypeError):
        return None


def _conv_payload(row: CandidateConversation) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "development_workspace_id": str(row.development_workspace_id),
        "research_gap_id": str(row.research_gap_id),
        "finalized_snapshot_id": str(row.finalized_snapshot_id),
        "snapshot_digest": row.snapshot_digest,
        "artifact_type": row.artifact_type,
        "artifact_id": str(row.artifact_id),
        "artifact_version": int(row.artifact_version or 1),
        "title": row.title,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _msg_payload(row: CandidateConversationMessage) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "conversation_id": str(row.conversation_id),
        "owner_id": row.owner_id,
        "role": row.role,
        "content": row.content,
        "intent": row.intent,
        "action_key": row.action_key,
        "artifact_version": int(row.artifact_version or 1),
        "search_queries": list(row.search_queries or []),
        "citations": list(row.citations or []),
        "revision_proposal_id": str(row.revision_proposal_id) if row.revision_proposal_id else None,
        "telemetry": dict(row.telemetry or {}),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _evidence_payload(row: CandidateEvidenceReference) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "development_workspace_id": str(row.development_workspace_id),
        "conversation_id": str(row.conversation_id) if row.conversation_id else None,
        "message_id": str(row.message_id) if row.message_id else None,
        "revision_proposal_id": str(row.revision_proposal_id) if row.revision_proposal_id else None,
        "artifact_type": row.artifact_type,
        "artifact_id": str(row.artifact_id),
        "source_title": row.source_title,
        "authors": list(row.authors or []),
        "publication_year": row.publication_year,
        "publisher_or_repo": row.publisher_or_repo,
        "url": row.url,
        "doi": row.doi,
        "retrieved_date": row.retrieved_date,
        "extracted_passage": row.extracted_passage,
        "evidence_type": row.evidence_type,
        "stance": row.stance,
        "source_provider": row.source_provider,
        "is_peer_reviewed": row.is_peer_reviewed,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _proposal_payload(row: CandidateRevisionProposal) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "development_workspace_id": str(row.development_workspace_id),
        "conversation_id": str(row.conversation_id) if row.conversation_id else None,
        "artifact_type": row.artifact_type,
        "artifact_id": str(row.artifact_id),
        "parent_version": int(row.parent_version or 1),
        "parent_snapshot": dict(row.parent_snapshot or {}),
        "proposed_content": dict(row.proposed_content or {}),
        "changed_fields": list(row.changed_fields or []),
        "diff_items": list(row.diff_items or []),
        "explanation": row.explanation,
        "evidence_references": list(row.evidence_references or []),
        "ai_model": row.ai_model,
        "status": row.status,
        "reviewer_notes": row.reviewer_notes or "",
        "accepted_version": row.accepted_version,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class PostgresCopilotRepository:
    """Owner- and workspace-scoped persistence for candidate Co-pilot sessions & versioned revisions."""

    def __init__(self, session_factory=SessionLocal) -> None:
        self._session_factory = session_factory
        self._dev_repo = PostgresGapDevelopmentRepository(session_factory=session_factory)
        self._ctx_builder = CandidateContextBuilder()

    def load_candidate_bundle(
        self,
        *,
        owner_id: str,
        workspace_id: str,
        artifact_type: str,
        artifact_id: str,
    ) -> CandidateContextBundle:
        if artifact_type not in _ALLOWED_ARTIFACT_TYPES:
            raise ResearchInputValidationError(f"Unsupported Co-pilot artifact type '{artifact_type}'.")
        hydrated = self._dev_repo.hydrate_workspace(owner_id, workspace_id)
        if hydrated is None:
            raise AnalysisNotFoundError("Development workspace was not found for this user.")
        bundle = self._ctx_builder.build(
            hydrated,
            artifact_type=artifact_type,
            artifact_id=artifact_id,
        )
        if bundle is None:
            raise AnalysisNotFoundError(
                f"{artifact_type} '{artifact_id}' was not found inside this development workspace."
            )
        return bundle

    def get_or_create_conversation(
        self,
        *,
        owner_id: str,
        bundle: CandidateContextBundle,
    ) -> dict[str, Any]:
        ws_uuid = _uuid(bundle.development_workspace_id)
        art_uuid = _uuid(bundle.artifact_id)
        with self._session_factory() as session:
            with session.begin():
                conv = session.scalar(
                    select(CandidateConversation)
                    .where(
                        CandidateConversation.owner_id == owner_id,
                        CandidateConversation.development_workspace_id == ws_uuid,
                        CandidateConversation.artifact_type == bundle.artifact_type,
                        CandidateConversation.artifact_id == art_uuid,
                        CandidateConversation.status == "active",
                    )
                    .order_by(desc(CandidateConversation.updated_at))
                )
                if conv is None:
                    conv = CandidateConversation(
                        owner_id=owner_id,
                        project_id=_uuid(bundle.project_id),
                        development_workspace_id=ws_uuid,
                        research_gap_id=_uuid(bundle.research_gap_id),
                        finalized_snapshot_id=_uuid(bundle.finalized_snapshot_id),
                        snapshot_digest=bundle.snapshot_digest,
                        artifact_type=bundle.artifact_type,
                        artifact_id=art_uuid,
                        artifact_version=int(bundle.artifact_version or 1),
                        title=str(bundle.candidate.get("title") or "Co-pilot Discussion")[:300],
                        status="active",
                    )
                    session.add(conv)
                    session.flush()
                elif conv.artifact_version != bundle.artifact_version:
                    conv.artifact_version = int(bundle.artifact_version or 1)
                    session.flush()

                msgs = session.scalars(
                    select(CandidateConversationMessage)
                    .where(
                        CandidateConversationMessage.owner_id == owner_id,
                        CandidateConversationMessage.conversation_id == conv.id,
                    )
                    .order_by(CandidateConversationMessage.created_at)
                ).all()

                ev_rows = session.scalars(
                    select(CandidateEvidenceReference)
                    .where(
                        CandidateEvidenceReference.owner_id == owner_id,
                        CandidateEvidenceReference.development_workspace_id == ws_uuid,
                        CandidateEvidenceReference.artifact_type == bundle.artifact_type,
                        CandidateEvidenceReference.artifact_id == art_uuid,
                    )
                    .order_by(desc(CandidateEvidenceReference.created_at))
                    .limit(40)
                ).all()

                prop_rows = session.scalars(
                    select(CandidateRevisionProposal)
                    .where(
                        CandidateRevisionProposal.owner_id == owner_id,
                        CandidateRevisionProposal.development_workspace_id == ws_uuid,
                        CandidateRevisionProposal.artifact_type == bundle.artifact_type,
                        CandidateRevisionProposal.artifact_id == art_uuid,
                    )
                    .order_by(desc(CandidateRevisionProposal.created_at))
                    .limit(20)
                ).all()

                return {
                    "conversation": _conv_payload(conv),
                    "messages": [_msg_payload(m) for m in msgs],
                    "evidence_references": [_evidence_payload(e) for e in ev_rows],
                    "revision_proposals": [_proposal_payload(p) for p in prop_rows],
                }

    def clear_conversation(
        self,
        *,
        owner_id: str,
        workspace_id: str,
        artifact_type: str,
        artifact_id: str,
    ) -> None:
        ws_uuid = _uuid(workspace_id)
        art_uuid = _uuid(artifact_id)
        with self._session_factory() as session:
            with session.begin():
                rows = session.scalars(
                    select(CandidateConversation).where(
                        CandidateConversation.owner_id == owner_id,
                        CandidateConversation.development_workspace_id == ws_uuid,
                        CandidateConversation.artifact_type == artifact_type,
                        CandidateConversation.artifact_id == art_uuid,
                        CandidateConversation.status == "active",
                    )
                ).all()
                for row in rows:
                    row.status = "archived"
                    row.updated_at = datetime.now(timezone.utc)
                session.flush()

    def append_message(
        self,
        *,
        owner_id: str,
        conversation_id: str,
        role: str,
        content: str,
        intent: str = "direct_discussion",
        action_key: str | None = None,
        artifact_version: int = 1,
        search_queries: list[str] | None = None,
        citations: list[dict[str, Any]] | None = None,
        revision_proposal_id: str | None = None,
        telemetry: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        conv_uuid = _uuid(conversation_id)
        with self._session_factory() as session:
            with session.begin():
                conv = session.get(CandidateConversation, conv_uuid)
                if conv is None or conv.owner_id != owner_id:
                    raise AnalysisNotFoundError("Co-pilot conversation was not found for this user.")
                msg = CandidateConversationMessage(
                    conversation_id=conv.id,
                    owner_id=owner_id,
                    role=role,
                    content=content,
                    intent=intent,
                    action_key=action_key,
                    artifact_version=int(artifact_version or 1),
                    search_queries=list(search_queries or []),
                    citations=list(citations or []),
                    revision_proposal_id=_maybe_uuid(revision_proposal_id),
                    telemetry=dict(telemetry or {}),
                )
                session.add(msg)
                conv.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _msg_payload(msg)

    def save_evidence_reference(
        self,
        *,
        owner_id: str,
        bundle: CandidateContextBundle,
        conversation_id: str | None,
        message_id: str | None,
        citation: EvidenceCitation,
        revision_proposal_id: str | None = None,
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = CandidateEvidenceReference(
                    owner_id=owner_id,
                    project_id=_uuid(bundle.project_id),
                    development_workspace_id=_uuid(bundle.development_workspace_id),
                    conversation_id=_maybe_uuid(conversation_id),
                    message_id=_maybe_uuid(message_id),
                    revision_proposal_id=_maybe_uuid(revision_proposal_id),
                    artifact_type=bundle.artifact_type,
                    artifact_id=_uuid(bundle.artifact_id),
                    source_title=citation.source_title[:500],
                    authors=list(citation.authors),
                    publication_year=citation.publication_year,
                    publisher_or_repo=citation.publisher_or_repo[:250],
                    url=citation.url[:1000],
                    doi=citation.doi[:200] if citation.doi else None,
                    retrieved_date=citation.retrieved_date[:64],
                    extracted_passage=citation.extracted_passage,
                    evidence_type=citation.evidence_type,
                    stance=citation.stance,
                    source_provider=citation.source_provider[:64],
                    is_peer_reviewed=citation.is_peer_reviewed,
                )
                session.add(row)
                session.flush()
                return _evidence_payload(row)

    def save_revision_proposal(
        self,
        *,
        owner_id: str,
        proposal: CandidateRevisionProposalData,
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = CandidateRevisionProposal(
                    owner_id=owner_id,
                    project_id=_uuid(proposal.project_id),
                    development_workspace_id=_uuid(proposal.development_workspace_id),
                    conversation_id=_maybe_uuid(proposal.conversation_id),
                    artifact_type=proposal.artifact_type,
                    artifact_id=_uuid(proposal.artifact_id),
                    parent_version=int(proposal.parent_version or 1),
                    parent_snapshot=copy.deepcopy(proposal.parent_snapshot),
                    proposed_content=copy.deepcopy(proposal.proposed_content),
                    changed_fields=list(proposal.changed_fields),
                    diff_items=[d.model_dump() for d in proposal.diff_items],
                    explanation=proposal.explanation,
                    evidence_references=[e.model_dump() for e in proposal.evidence_references],
                    ai_model=proposal.ai_model[:120],
                    status=proposal.status,
                    reviewer_notes=proposal.reviewer_notes,
                )
                session.add(row)
                session.flush()
                return _proposal_payload(row)

    def accept_revision(
        self,
        *,
        owner_id: str,
        workspace_id: str,
        proposal_id: str,
        edited_content: dict[str, Any] | None = None,
        reviewer_notes: str = "",
    ) -> dict[str, Any]:
        hydrated_check = self._dev_repo.hydrate_workspace(owner_id, workspace_id)
        if hydrated_check is None:
            raise AnalysisNotFoundError("Development workspace was not found for this user.")
        live_state = hydrated_check.get("live_gap_state") or {}
        if not live_state.get("is_snapshot_active"):
            raise ResearchInputValidationError(
                live_state.get("eligibility_message")
                or "Gap snapshot is no longer active; cannot apply revision."
            )

        ws_uuid = _uuid(workspace_id)
        prop_uuid = _uuid(proposal_id)

        with self._session_factory() as session:
            with session.begin():
                prop = session.get(CandidateRevisionProposal, prop_uuid)
                if (
                    prop is None
                    or prop.owner_id != owner_id
                    or prop.development_workspace_id != ws_uuid
                ):
                    raise AnalysisNotFoundError("Revision proposal was not found in this workspace.")
                if prop.status != "proposed":
                    raise ResearchInputValidationError(
                        f"Revision proposal already has status '{prop.status}'."
                    )

                ws = session.get(GapDevelopmentWorkspace, ws_uuid)
                if ws is None or ws.owner_id != owner_id:
                    raise AnalysisNotFoundError("Development workspace was not found for this user.")

                allowed_fields = {
                    f for f, _ in RevisionComparisonService.editable_fields(prop.artifact_type)
                }
                final_content = copy.deepcopy(prop.proposed_content or {})
                source_kind = "copilot_revision"
                if edited_content and isinstance(edited_content, dict):
                    source_kind = "copilot_edited_revision"
                    for k, v in edited_content.items():
                        if k in allowed_fields and v is not None:
                            final_content[k] = v

                now = datetime.now(timezone.utc)
                artifact_dict: dict[str, Any]

                if prop.artifact_type == "hypothesis":
                    target = session.get(ResearchHypothesis, prop.artifact_id)
                    if target is None or target.owner_id != owner_id or target.project_id != ws.project_id:
                        raise AnalysisNotFoundError("Target hypothesis was not found.")
                    current_ver = int(target.version or 1)
                    if current_ver != int(prop.parent_version):
                        raise RevisionConflictError(
                            f"Hypothesis is now at version v{current_ver}, while this proposal targeted v{prop.parent_version}. "
                            "Generate or refresh a revision against the latest version."
                        )
                    current_payload = _hypothesis_payload(target)
                    before_snap = RevisionComparisonService.extract_snapshot("hypothesis", current_payload)
                    changed_fields, _ = RevisionComparisonService.compute_diff(
                        "hypothesis", before_snap, final_content
                    )
                    new_ver = current_ver + 1
                    hist = list(target.version_history or [])
                    hist.append(
                        build_revision_history_entry(
                            previous_version=current_ver,
                            new_version=new_ver,
                            previous_content=before_snap,
                            changed_fields=changed_fields,
                            source=source_kind,
                            summary=(reviewer_notes or prop.explanation or "Co-pilot revision accepted")[:400],
                            proposal_id=str(prop.id),
                            actor=owner_id,
                            prior_status=target.status,
                        )
                    )
                    for fname in allowed_fields:
                        if fname in final_content:
                            setattr(target, fname, final_content[fname])
                    target.version = new_ver
                    target.version_history = hist
                    # Clear prior approval on content change; researcher must explicitly re-approve
                    target.status = "proposed"
                    target.updated_at = now
                    session.flush()
                    artifact_dict = _hypothesis_payload(target)

                    if ws.selected_hypothesis_id == target.id:
                        stages = dict(ws.stage_statuses or default_stage_statuses())
                        stages["hypothesis"] = "in_progress"
                        ws.stage_statuses = stages
                        ws.selected_hypothesis_id = None

                elif prop.artifact_type == "solution_design":
                    target = session.get(SolutionDesign, prop.artifact_id)
                    if target is None or target.owner_id != owner_id or target.project_id != ws.project_id:
                        raise AnalysisNotFoundError("Target solution design was not found.")
                    current_ver = int(target.version or 1)
                    if current_ver != int(prop.parent_version):
                        raise RevisionConflictError(
                            f"Solution design is now at version v{current_ver}, while this proposal targeted v{prop.parent_version}. "
                            "Generate or refresh a revision against the latest version."
                        )
                    if target.model_strategy == "custom_from_scratch":
                        final_content["model_strategy"] = "custom_from_scratch"
                    if final_content.get("model_strategy") == "pretrained_adaptation" and not str(
                        final_content.get("pretrained_justification") or ""
                    ).strip():
                        raise ResearchInputValidationError(
                            "pretrained_adaptation requires an explicit pretrained_justification."
                        )

                    current_payload = _solution_payload(target)
                    before_snap = RevisionComparisonService.extract_snapshot("solution_design", current_payload)
                    changed_fields, _ = RevisionComparisonService.compute_diff(
                        "solution_design", before_snap, final_content
                    )
                    new_ver = current_ver + 1
                    hist = list(target.version_history or [])
                    hist.append(
                        build_revision_history_entry(
                            previous_version=current_ver,
                            new_version=new_ver,
                            previous_content=before_snap,
                            changed_fields=changed_fields,
                            source=source_kind,
                            summary=(reviewer_notes or prop.explanation or "Co-pilot revision accepted")[:400],
                            proposal_id=str(prop.id),
                            actor=owner_id,
                            prior_status=target.status,
                        )
                    )
                    for fname in allowed_fields:
                        if fname in final_content:
                            setattr(target, fname, final_content[fname])
                    target.version = new_ver
                    target.version_history = hist
                    target.status = "proposed"
                    target.updated_at = now
                    session.flush()
                    artifact_dict = _solution_payload(target)

                    if ws.selected_solution_id == target.id:
                        stages = dict(ws.stage_statuses or default_stage_statuses())
                        stages["solution_design"] = "in_progress"
                        ws.stage_statuses = stages
                        ws.selected_solution_id = None

                else:  # methodology
                    target = session.get(ResearchMethodology, prop.artifact_id)
                    if target is None or target.owner_id != owner_id or target.project_id != ws.project_id:
                        raise AnalysisNotFoundError("Target methodology was not found.")
                    current_ver = int(target.version or 1)
                    if current_ver != int(prop.parent_version):
                        raise RevisionConflictError(
                            f"Methodology is now at version v{current_ver}, while this proposal targeted v{prop.parent_version}. "
                            "Generate or refresh a revision against the latest version."
                        )
                    current_payload = _methodology_payload(target)
                    before_snap = RevisionComparisonService.extract_snapshot("methodology", current_payload)
                    changed_fields, _ = RevisionComparisonService.compute_diff(
                        "methodology", before_snap, final_content
                    )
                    new_ver = current_ver + 1
                    hist = list(target.version_history or [])
                    hist.append(
                        build_revision_history_entry(
                            previous_version=current_ver,
                            new_version=new_ver,
                            previous_content=before_snap,
                            changed_fields=changed_fields,
                            source=source_kind,
                            summary=(reviewer_notes or prop.explanation or "Co-pilot revision accepted")[:400],
                            proposal_id=str(prop.id),
                            actor=owner_id,
                        )
                    )
                    for fname in allowed_fields:
                        if fname in final_content:
                            setattr(target, fname, final_content[fname])
                    target.version = new_ver
                    target.version_history = hist
                    target.updated_at = now
                    session.flush()
                    artifact_dict = _methodology_payload(target)

                    # Methodology approval lives on workspace stage_statuses; clear prior approval on revision
                    stages = dict(ws.stage_statuses or default_stage_statuses())
                    stages["methodology"] = "in_progress"
                    ws.stage_statuses = stages

                # Mark this proposal accepted, supersede competing open proposals for this artifact
                prop.status = "accepted"
                prop.accepted_version = new_ver
                prop.reviewer_notes = reviewer_notes or ""
                prop.proposed_content = final_content
                prop.changed_fields = changed_fields
                prop.updated_at = now

                siblings = session.scalars(
                    select(CandidateRevisionProposal).where(
                        CandidateRevisionProposal.owner_id == owner_id,
                        CandidateRevisionProposal.development_workspace_id == ws_uuid,
                        CandidateRevisionProposal.artifact_type == prop.artifact_type,
                        CandidateRevisionProposal.artifact_id == prop.artifact_id,
                        CandidateRevisionProposal.status == "proposed",
                        CandidateRevisionProposal.id != prop.id,
                    )
                ).all()
                for sib in siblings:
                    sib.status = "superseded"
                    sib.updated_at = now

                ws_hist = list(ws.stage_history or [])
                ws_hist.append(
                    {
                        "action": f"{prop.artifact_type}_revision_accepted",
                        "from_stage": ws.current_stage,
                        "to_stage": ws.current_stage,
                        "actor": owner_id,
                        "note": (
                            f"Accepted Co-pilot revision on {prop.artifact_type} "
                            f"(v{prop.parent_version} -> v{new_ver}). Explicit approval required before advancing."
                        ),
                        "timestamp": now.isoformat(),
                    }
                )
                ws.stage_history = ws_hist
                ws.updated_at = now
                session.flush()
                prop_dict = _proposal_payload(prop)

        hydrated_after = self._dev_repo.hydrate_workspace(owner_id, workspace_id)
        return {
            "proposal": prop_dict,
            "artifact": artifact_dict,
            "workspace": hydrated_after,
        }

    def reject_revision(
        self,
        *,
        owner_id: str,
        workspace_id: str,
        proposal_id: str,
        reviewer_notes: str = "",
    ) -> dict[str, Any]:
        ws_uuid = _uuid(workspace_id)
        prop_uuid = _uuid(proposal_id)
        with self._session_factory() as session:
            with session.begin():
                prop = session.get(CandidateRevisionProposal, prop_uuid)
                if (
                    prop is None
                    or prop.owner_id != owner_id
                    or prop.development_workspace_id != ws_uuid
                ):
                    raise AnalysisNotFoundError("Revision proposal was not found in this workspace.")
                if prop.status != "proposed":
                    raise ResearchInputValidationError(
                        f"Revision proposal already has status '{prop.status}'."
                    )
                prop.status = "rejected"
                prop.reviewer_notes = reviewer_notes or ""
                prop.updated_at = datetime.now(timezone.utc)
                session.flush()
                return {"proposal": _proposal_payload(prop)}
