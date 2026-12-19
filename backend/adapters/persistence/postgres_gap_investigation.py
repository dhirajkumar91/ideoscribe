"""PostgreSQL persistence adapter for Interactive Research Gap Investigation & Lifecycle."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import desc, or_, select

from database.models.gap_investigation import (
    GapDecisionRecord,
    GapFinalizedSnapshot,
    GapInvestigationSession,
    GapProposal,
    GapRelationship,
    ResearchGap,
    ResearchGapVersion,
)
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
from database.session import SessionLocal
from research_core.exceptions import (
    AnalysisNotFoundError,
    ResearchInputValidationError,
)
from research_core.ownership import (
    OwnershipContext,
    OwnershipViolationError,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.services.gap_development.eligibility import (
    VerifiedGapEligibilityService,
    compute_snapshot_checksum,
)
from research_core.services.gap_investigation.state_machine import (
    GAP_LIFECYCLE_STATES,
    allowed_actions_for_state,
    assert_development_eligible,
    validate_state_transition,
)


def _uuid(value: str | UUID) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _maybe_uuid(value: str | UUID | None) -> UUID | None:
    if not value:
        return None
    try:
        return _uuid(value)
    except (ValueError, TypeError):
        return None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _snapshot_checksum(payload: dict[str, Any]) -> str:
    return compute_snapshot_checksum(payload)


def _authorize_row(owner_id: str, row_owner_id: str, project_id: str, resource_id: str) -> None:
    ctx = OwnershipContext(owner_id=owner_id, project_id=project_id, scope="project")
    authorize_resource_access(
        ctx,
        ResourceOwnershipRecord(
            resource_id=resource_id,
            resource_type="project",
            owner_id=row_owner_id,
            project_id=project_id,
        ),
    )


def _gap_version_payload(row: ResearchGapVersion) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "research_gap_id": str(row.research_gap_id),
        "project_id": str(row.project_id),
        "version_number": row.version_number,
        "title": row.title,
        "description": row.description,
        "research_question": row.research_question,
        "primary_dimension": row.primary_dimension,
        "originating_papers": row.originating_papers or [],
        "known_limitations": row.known_limitations or [],
        "unresolved_assumptions": row.unresolved_assumptions or [],
        "change_type": row.change_type,
        "change_reason": row.change_reason,
        "changed_by": row.changed_by,
        "verification_report_id": str(row.verification_report_id) if row.verification_report_id else None,
        "is_finalized_snapshot": bool(row.is_finalized_snapshot),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _snapshot_payload(row: GapFinalizedSnapshot) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "research_gap_id": str(row.research_gap_id),
        "gap_version_id": str(row.gap_version_id),
        "project_id": str(row.project_id),
        "title": row.title,
        "description": row.description,
        "research_question": row.research_question,
        "primary_dimension": row.primary_dimension,
        "originating_papers": row.originating_papers or [],
        "supporting_evidence": row.supporting_evidence or [],
        "contradicting_evidence": row.contradicting_evidence or [],
        "verification_report_ids": row.verification_report_ids or [],
        "known_limitations": row.known_limitations or [],
        "unresolved_assumptions": row.unresolved_assumptions or [],
        "final_notes": row.final_notes,
        "approved_by": row.approved_by,
        "content_checksum": row.content_checksum,
        "immutable_locked": bool(row.immutable_locked),
        "approved_at": row.approved_at.isoformat() if row.approved_at else None,
    }


def _decision_payload(row: GapDecisionRecord) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "research_gap_id": str(row.research_gap_id),
        "gap_version_id": str(row.gap_version_id) if row.gap_version_id else None,
        "decision_type": row.decision_type,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "reason": row.reason,
        "notes": row.notes,
        "decided_by": row.decided_by,
        "metadata": row.metadata_json or {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _proposal_payload(row: GapProposal) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "research_gap_id": str(row.research_gap_id) if row.research_gap_id else None,
        "project_id": str(row.project_id),
        "conversation_id": str(row.conversation_id) if row.conversation_id else None,
        "proposal_type": row.proposal_type,
        "status": row.status,
        "proposal_payload": row.proposal_payload or {},
        "rationale": row.rationale,
        "proposed_by": row.proposed_by,
        "resolved_by": row.resolved_by,
        "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _session_payload(row: GapInvestigationSession, conversation: ResearchConversation | None = None) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "research_gap_id": str(row.research_gap_id),
        "project_id": str(row.project_id),
        "conversation_id": str(row.conversation_id),
        "active_gap_version_id": str(row.active_gap_version_id) if row.active_gap_version_id else None,
        "status": row.status,
        "is_primary": bool(row.is_primary),
        "context_snapshot": row.context_snapshot or {},
        "conversation_title": conversation.title if conversation else None,
        "web_search_enabled": bool(conversation.web_search_enabled) if conversation else False,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "last_activity_at": row.last_activity_at.isoformat() if row.last_activity_at else None,
    }


def _gap_payload(
    row: ResearchGap,
    *,
    sessions: list[dict[str, Any]] | None = None,
    pending_proposals_count: int = 0,
    relationships: list[dict[str, Any]] | None = None,
    eligibility: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if eligibility is not None:
        dev_eligible = bool(eligibility["development_eligible"])
        approved_snapshot_id = eligibility["approved_snapshot_id"]
        approved_snapshot_version = eligibility["approved_snapshot_version"]
        eligibility_reason = eligibility["development_eligibility_reason"]
    else:
        dev_eligible = bool(
            row.status == "verified"
            and not row.is_discarded
            and row.finalized_snapshot_id is not None
        )
        approved_snapshot_id = str(row.finalized_snapshot_id) if (dev_eligible and row.finalized_snapshot_id) else None
        approved_snapshot_version = row.current_version_number if dev_eligible else None
        eligibility_reason = (
            None
            if dev_eligible
            else (
                "Verified research gap is missing an approved immutable snapshot. "
                "Review verification evidence and complete snapshot approval before starting development."
                if row.status == "verified" and not row.is_discarded
                else None
            )
        )
    actions = allowed_actions_for_state(
        row.status,
        is_discarded=bool(row.is_discarded),
        development_eligible=dev_eligible,
    )
    primary_session = sessions[0] if sessions else None
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "owner_id": row.owner_id,
        "external_gap_key": row.external_gap_key,
        "source_gap_report_id": str(row.source_gap_report_id) if row.source_gap_report_id else None,
        "title": row.title,
        "description": row.description,
        "research_question": row.research_question,
        "primary_dimension": row.primary_dimension,
        "gap_origin": row.gap_origin,
        "confidence": row.confidence,
        "why_it_matters": row.why_it_matters,
        "originating_papers": row.originating_papers or [],
        "source_paper_ids": row.source_paper_ids or [],
        "evidence_summary": row.evidence_summary or [],
        "known_limitations": row.known_limitations or [],
        "unresolved_assumptions": row.unresolved_assumptions or [],
        "status": row.status,
        "previous_status": row.previous_status,
        "current_version_id": str(row.current_version_id) if row.current_version_id else None,
        "current_version_number": row.current_version_number,
        "latest_verification_report_id": str(row.latest_verification_report_id) if row.latest_verification_report_id else None,
        "verification_status": row.last_verification_status,
        "supporting_evidence_count": row.supporting_evidence_count,
        "contradicting_evidence_count": row.contradicting_evidence_count,
        "finalized": dev_eligible,
        "development_eligible": dev_eligible,
        "approved_snapshot_id": approved_snapshot_id,
        "approved_snapshot_version": approved_snapshot_version,
        "development_eligibility_reason": eligibility_reason,
        "finalized_snapshot_id": str(row.finalized_snapshot_id) if row.finalized_snapshot_id else None,
        "finalized_at": row.finalized_at.isoformat() if row.finalized_at else None,
        "finalized_by": row.finalized_by,
        "decision_reason": row.decision_reason,
        "is_discarded": bool(row.is_discarded),
        "discarded_at": row.discarded_at.isoformat() if row.discarded_at else None,
        "discarded_by": row.discarded_by,
        "discard_reason": row.discard_reason,
        "allowed_actions": actions,
        "investigation_status": primary_session["status"] if primary_session else "not_started",
        "primary_conversation_id": primary_session["conversation_id"] if primary_session else None,
        "investigation_sessions": sessions or [],
        "pending_proposals_count": pending_proposals_count,
        "relationships": relationships or [],
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class PostgresGapInvestigationRepository:
    """Owner-scoped repository managing ResearchGap lifecycle, versions, sessions, verification, and snapshots."""

    def __init__(self, session_factory=SessionLocal) -> None:
        self._session_factory = session_factory

    def resolve_project(self, owner_id: str, project_ref: str) -> dict[str, Any]:
        with self._session_factory() as session:
            parsed = _maybe_uuid(project_ref)
            if parsed is not None:
                row = session.scalar(
                    select(ResearchProject).where(
                        ResearchProject.owner_id == owner_id,
                        or_(
                            ResearchProject.id == parsed,
                            ResearchProject.external_id == project_ref,
                        ),
                    )
                )
            else:
                row = session.scalar(
                    select(ResearchProject).where(
                        ResearchProject.owner_id == owner_id,
                        ResearchProject.external_id == project_ref,
                    )
                )
            if row is None:
                raise AnalysisNotFoundError("Project was not found for this user.")
            return {
                "id": str(row.id),
                "owner_id": row.owner_id,
                "external_id": row.external_id,
                "name": row.name,
                "description": row.description,
            }

    def _get_authorized_gap_row(self, session, owner_id: str, gap_id: str) -> ResearchGap:
        parsed = _maybe_uuid(gap_id)
        if parsed is None:
            raise ResearchInputValidationError("Invalid research gap ID.")
        row = session.get(ResearchGap, parsed)
        if row is None:
            raise AnalysisNotFoundError("Research gap was not found.")
        _authorize_row(owner_id, row.owner_id, str(row.project_id), str(row.id))
        return row

    def _create_version(
        self,
        session,
        *,
        gap: ResearchGap,
        version_number: int,
        change_type: str,
        change_reason: str,
        changed_by: str,
        verification_report_id: UUID | None = None,
        is_finalized_snapshot: bool = False,
    ) -> ResearchGapVersion:
        ver = ResearchGapVersion(
            research_gap_id=gap.id,
            project_id=gap.project_id,
            owner_id=gap.owner_id,
            version_number=version_number,
            title=gap.title,
            description=gap.description,
            research_question=gap.research_question,
            primary_dimension=gap.primary_dimension,
            originating_papers=list(gap.originating_papers or []),
            known_limitations=list(gap.known_limitations or []),
            unresolved_assumptions=list(gap.unresolved_assumptions or []),
            change_type=change_type,
            change_reason=change_reason,
            changed_by=changed_by,
            verification_report_id=verification_report_id,
            is_finalized_snapshot=is_finalized_snapshot,
        )
        session.add(ver)
        session.flush()
        gap.current_version_id = ver.id
        gap.current_version_number = version_number
        from research_core.services.chat.context_loader import invalidate_project_context_cache

        invalidate_project_context_cache(str(gap.project_id))
        return ver

    def _record_decision(
        self,
        session,
        *,
        gap: ResearchGap,
        decision_type: str,
        from_status: str,
        to_status: str,
        reason: str,
        notes: str,
        decided_by: str,
        metadata: dict[str, Any] | None = None,
    ) -> GapDecisionRecord:
        decision = GapDecisionRecord(
            research_gap_id=gap.id,
            project_id=gap.project_id,
            owner_id=gap.owner_id,
            gap_version_id=gap.current_version_id,
            decision_type=decision_type,
            from_status=from_status,
            to_status=to_status,
            reason=reason,
            notes=notes,
            decided_by=decided_by,
            metadata_json=metadata or {},
        )
        session.add(decision)
        from research_core.services.chat.context_loader import invalidate_project_context_cache

        invalidate_project_context_cache(str(gap.project_id))
        return decision

    def _hydrate_snapshot_eligibility_map(self, session, rows: list[ResearchGap]) -> dict[UUID, dict[str, Any]]:
        """Verify approved snapshots in batch to derive backend development eligibility."""
        snap_ids = [r.finalized_snapshot_id for r in rows if r.finalized_snapshot_id]
        snaps_by_id: dict[UUID, GapFinalizedSnapshot] = {}
        versions_by_id: dict[UUID, ResearchGapVersion] = {}
        if snap_ids:
            snap_rows = session.scalars(
                select(GapFinalizedSnapshot).where(GapFinalizedSnapshot.id.in_(snap_ids))
            ).all()
            snaps_by_id = {s.id: s for s in snap_rows}
            ver_ids = [s.gap_version_id for s in snap_rows if s.gap_version_id]
            if ver_ids:
                for vr in session.scalars(
                    select(ResearchGapVersion).where(ResearchGapVersion.id.in_(ver_ids))
                ).all():
                    versions_by_id[vr.id] = vr

        result: dict[UUID, dict[str, Any]] = {}
        for row in rows:
            if row.is_discarded or row.status == "discarded":
                result[row.id] = {
                    "development_eligible": False,
                    "approved_snapshot_id": None,
                    "approved_snapshot_version": None,
                    "development_eligibility_reason": "Discarded research gaps cannot enter hypothesis and model development.",
                }
                continue
            if row.status != "verified":
                result[row.id] = {
                    "development_eligible": False,
                    "approved_snapshot_id": None,
                    "approved_snapshot_version": None,
                    "development_eligibility_reason": (
                        f"Only verified research gaps with an approved immutable snapshot can enter development "
                        f"(current status: '{row.status}')."
                    ),
                }
                continue
            if not row.finalized_snapshot_id:
                result[row.id] = {
                    "development_eligible": False,
                    "approved_snapshot_id": None,
                    "approved_snapshot_version": None,
                    "development_eligibility_reason": (
                        "Verified research gap is missing an approved immutable snapshot. "
                        "Review verification evidence and complete snapshot approval before starting development."
                    ),
                }
                continue
            snap = snaps_by_id.get(row.finalized_snapshot_id)
            try:
                VerifiedGapEligibilityService.verify_snapshot_integrity(
                    gap=row,
                    snapshot=snap,
                    expected_snapshot_id=str(row.finalized_snapshot_id),
                )
            except ResearchInputValidationError as exc:
                result[row.id] = {
                    "development_eligible": False,
                    "approved_snapshot_id": None,
                    "approved_snapshot_version": None,
                    "development_eligibility_reason": str(exc),
                }
                continue
            assert snap is not None
            vr = versions_by_id.get(snap.gap_version_id) if snap.gap_version_id else None
            result[row.id] = {
                "development_eligible": True,
                "approved_snapshot_id": str(snap.id),
                "approved_snapshot_version": vr.version_number if vr else int(row.current_version_number or 1),
                "development_eligibility_reason": None,
            }
        return result

    def _hydrate_gap_extras(self, session, gap_ids: list[UUID]) -> tuple[dict[UUID, list[dict[str, Any]]], dict[UUID, int], dict[UUID, list[dict[str, Any]]]]:
        if not gap_ids:
            return {}, {}, {}
        sessions_map: dict[UUID, list[dict[str, Any]]] = {gid: [] for gid in gap_ids}
        sess_rows = session.scalars(
            select(GapInvestigationSession)
            .where(GapInvestigationSession.research_gap_id.in_(gap_ids))
            .order_by(desc(GapInvestigationSession.last_activity_at))
        ).all()
        conv_ids = [s.conversation_id for s in sess_rows]
        conv_by_id: dict[UUID, ResearchConversation] = {}
        if conv_ids:
            for c in session.scalars(
                select(ResearchConversation).where(ResearchConversation.id.in_(conv_ids))
            ).all():
                conv_by_id[c.id] = c
        for s in sess_rows:
            conv = conv_by_id.get(s.conversation_id)
            if conv is not None and conv.archived_at is not None:
                continue
            sessions_map[s.research_gap_id].append(_session_payload(s, conv))

        pending_counts: dict[UUID, int] = {gid: 0 for gid in gap_ids}
        for prop in session.scalars(
            select(GapProposal).where(
                GapProposal.research_gap_id.in_(gap_ids),
                GapProposal.status == "pending",
            )
        ).all():
            if prop.research_gap_id:
                pending_counts[prop.research_gap_id] = pending_counts.get(prop.research_gap_id, 0) + 1

        rels_map: dict[UUID, list[dict[str, Any]]] = {gid: [] for gid in gap_ids}
        rel_rows = session.scalars(
            select(GapRelationship).where(
                or_(
                    GapRelationship.source_gap_id.in_(gap_ids),
                    GapRelationship.target_gap_id.in_(gap_ids),
                )
            )
        ).all()
        for rel in rel_rows:
            item = {
                "id": str(rel.id),
                "source_gap_id": str(rel.source_gap_id),
                "target_gap_id": str(rel.target_gap_id),
                "relationship_type": rel.relationship_type,
                "rationale": rel.rationale,
            }
            if rel.source_gap_id in rels_map:
                rels_map[rel.source_gap_id].append(item)
            if rel.target_gap_id in rels_map and rel.target_gap_id != rel.source_gap_id:
                rels_map[rel.target_gap_id].append(item)

        return sessions_map, pending_counts, rels_map

    def sync_discovered_gaps(
        self,
        owner_id: str,
        project_ref: str,
        items: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Persist newly discovered gaps idempotently without overwriting existing edits."""
        project = self.resolve_project(owner_id, project_ref)
        project_uuid = _uuid(project["id"])
        created_or_matched_ids: list[UUID] = []

        with self._session_factory.begin() as session:
            existing_rows = session.scalars(
                select(ResearchGap).where(
                    ResearchGap.project_id == project_uuid,
                    ResearchGap.owner_id == owner_id,
                )
            ).all()
            by_key: dict[tuple[str, str | None], ResearchGap] = {
                (r.external_gap_key, str(r.source_gap_report_id) if r.source_gap_report_id else None): r
                for r in existing_rows
            }
            by_external_only: dict[str, ResearchGap] = {r.external_gap_key: r for r in existing_rows}

            for item in items:
                ext_key = str(item.get("external_gap_key") or item.get("gap_id") or "").strip()[:200]
                if not ext_key:
                    continue
                report_uuid = _maybe_uuid(item.get("source_gap_report_id"))
                report_key = str(report_uuid) if report_uuid else None
                existing = by_key.get((ext_key, report_key)) or by_external_only.get(ext_key)
                if existing is not None:
                    # Keep researcher edits/status intact; backfill paper IDs if empty.
                    if not existing.source_paper_ids and item.get("source_paper_ids"):
                        existing.source_paper_ids = list(item["source_paper_ids"])
                    created_or_matched_ids.append(existing.id)
                    continue

                gap = ResearchGap(
                    project_id=project_uuid,
                    owner_id=owner_id,
                    external_gap_key=ext_key,
                    source_gap_report_id=report_uuid,
                    title=str(item.get("title") or ext_key)[:400],
                    description=str(item.get("description") or ""),
                    research_question=str(item.get("research_question") or ""),
                    primary_dimension=str(item.get("primary_dimension") or "general")[:100],
                    gap_origin=str(item.get("gap_origin") or "discovered")[:80],
                    confidence=str(item.get("confidence") or "medium")[:20],
                    why_it_matters=str(item.get("why_it_matters") or ""),
                    originating_papers=list(item.get("originating_papers") or []),
                    source_paper_ids=list(item.get("source_paper_ids") or []),
                    evidence_summary=list(item.get("evidence_summary") or []),
                    known_limitations=list(item.get("known_limitations") or []),
                    unresolved_assumptions=list(item.get("unresolved_assumptions") or []),
                    status="active",
                )
                session.add(gap)
                session.flush()
                self._create_version(
                    session,
                    gap=gap,
                    version_number=1,
                    change_type="initial_discovery",
                    change_reason="Synced from research gap analysis report",
                    changed_by=owner_id,
                )
                self._record_decision(
                    session,
                    gap=gap,
                    decision_type="discovered",
                    from_status="none",
                    to_status="active",
                    reason="Initial discovery",
                    notes="",
                    decided_by=owner_id,
                )
                by_key[(ext_key, report_key)] = gap
                by_external_only[ext_key] = gap
                created_or_matched_ids.append(gap.id)

            session.flush()
            from research_core.services.chat.context_loader import invalidate_project_context_cache

            invalidate_project_context_cache(str(project_uuid))
            rows = session.scalars(
                select(ResearchGap)
                .where(ResearchGap.project_id == project_uuid, ResearchGap.owner_id == owner_id)
                .order_by(desc(ResearchGap.updated_at))
            ).all()
            sessions_map, pending_counts, rels_map = self._hydrate_gap_extras(session, [r.id for r in rows])
            eligibility_map = self._hydrate_snapshot_eligibility_map(session, rows)
            return [
                _gap_payload(
                    r,
                    sessions=sessions_map.get(r.id),
                    pending_proposals_count=pending_counts.get(r.id, 0),
                    relationships=rels_map.get(r.id),
                    eligibility=eligibility_map.get(r.id),
                )
                for r in rows
            ]

    def list_project_gaps(
        self,
        owner_id: str,
        project_ref: str,
        *,
        status_filter: str | None = None,
        dimension: str | None = None,
        include_discarded: bool = False,
        search: str | None = None,
        sort_by: str = "updated_at",
    ) -> list[dict[str, Any]]:
        project = self.resolve_project(owner_id, project_ref)
        project_uuid = _uuid(project["id"])
        with self._session_factory() as session:
            stmt = select(ResearchGap).where(
                ResearchGap.project_id == project_uuid,
                ResearchGap.owner_id == owner_id,
            )
            if status_filter and status_filter != "all":
                if status_filter not in GAP_LIFECYCLE_STATES:
                    raise ResearchInputValidationError(
                        f"Invalid research gap status filter '{status_filter}'. "
                        f"Allowed values: {', '.join(GAP_LIFECYCLE_STATES)}."
                    )
                stmt = stmt.where(ResearchGap.status == status_filter)
            elif not include_discarded:
                stmt = stmt.where(ResearchGap.is_discarded.is_(False))
            if dimension and dimension != "all":
                stmt = stmt.where(ResearchGap.primary_dimension == dimension)
            rows = session.scalars(stmt).all()
            if search and search.strip():
                needle = search.strip().lower()
                rows = [
                    r
                    for r in rows
                    if needle in r.title.lower()
                    or needle in r.description.lower()
                    or needle in r.external_gap_key.lower()
                    or any(needle in str(p).lower() for p in (r.originating_papers or []))
                ]
            if sort_by == "confidence":
                rank = {"high": 0, "medium": 1, "low": 2}
                rows.sort(key=lambda r: (rank.get(str(r.confidence).lower(), 3), -(r.updated_at.timestamp() if r.updated_at else 0)))
            elif sort_by == "title":
                rows.sort(key=lambda r: r.title.lower())
            elif sort_by == "status":
                rows.sort(key=lambda r: (r.status, r.title.lower()))
            else:
                rows.sort(key=lambda r: r.updated_at.timestamp() if r.updated_at else 0, reverse=True)

            sessions_map, pending_counts, rels_map = self._hydrate_gap_extras(session, [r.id for r in rows])
            eligibility_map = self._hydrate_snapshot_eligibility_map(session, rows)
            return [
                _gap_payload(
                    r,
                    sessions=sessions_map.get(r.id),
                    pending_proposals_count=pending_counts.get(r.id, 0),
                    relationships=rels_map.get(r.id),
                    eligibility=eligibility_map.get(r.id),
                )
                for r in rows
            ]

    def get_gap_detail(self, owner_id: str, gap_id: str) -> dict[str, Any]:
        with self._session_factory() as session:
            gap = self._get_authorized_gap_row(session, owner_id, gap_id)
            versions = session.scalars(
                select(ResearchGapVersion)
                .where(ResearchGapVersion.research_gap_id == gap.id)
                .order_by(desc(ResearchGapVersion.version_number))
            ).all()
            decisions = session.scalars(
                select(GapDecisionRecord)
                .where(GapDecisionRecord.research_gap_id == gap.id)
                .order_by(desc(GapDecisionRecord.created_at))
            ).all()
            proposals = session.scalars(
                select(GapProposal)
                .where(
                    or_(
                        GapProposal.research_gap_id == gap.id,
                        GapProposal.project_id == gap.project_id,
                    )
                )
                .order_by(desc(GapProposal.created_at))
            ).all()
            proposals = [p for p in proposals if p.research_gap_id == gap.id]

            ver_reports = session.scalars(
                select(GapVerificationReport)
                .where(
                    GapVerificationReport.project_id == gap.project_id,
                    GapVerificationReport.owner_id == owner_id,
                    or_(
                        GapVerificationReport.research_gap_id == gap.id,
                        GapVerificationReport.gap_id == str(gap.id),
                        GapVerificationReport.gap_id == gap.external_gap_key,
                    ),
                )
                .order_by(desc(GapVerificationReport.created_at))
            ).all()

            report_ids = [vr.id for vr in ver_reports]
            evidence_by_report: dict[UUID, list[dict[str, Any]]] = {rid: [] for rid in report_ids}
            supporting_evidence: list[dict[str, Any]] = []
            contradicting_evidence: list[dict[str, Any]] = []
            if report_ids:
                ev_rows = session.scalars(
                    select(GapEvidence).where(GapEvidence.verification_report_id.in_(report_ids))
                ).all()
                for ev in ev_rows:
                    ev_dict = {
                        "id": str(ev.id),
                        "verification_report_id": str(ev.verification_report_id),
                        "source_title": ev.source_title,
                        "source_identifier_or_url": ev.source_identifier_or_url,
                        "publication_date": ev.publication_date,
                        "retrieval_date": ev.retrieval_date,
                        "evidence_type": ev.evidence_type,
                        "classification": ev.classification,
                        "explanation": ev.explanation,
                        "confidence": ev.confidence,
                        "limitations": ev.limitations,
                    }
                    evidence_by_report[ev.verification_report_id].append(ev_dict)
                    if ev.classification == "supporting":
                        supporting_evidence.append(ev_dict)
                    elif ev.classification in {"contradicting", "potentially_solved"}:
                        contradicting_evidence.append(ev_dict)

            verification_payloads = [
                {
                    "id": str(vr.id),
                    "gap_id": vr.gap_id,
                    "research_gap_id": str(vr.research_gap_id) if vr.research_gap_id else str(gap.id),
                    "gap_version_id": str(vr.gap_version_id) if vr.gap_version_id else None,
                    "verification_mode": vr.verification_mode,
                    "verification_status": vr.verification_status,
                    "novelty_verdict": vr.novelty_verdict,
                    "summary": vr.summary,
                    "supporting_count": vr.supporting_count,
                    "contradicting_count": vr.contradicting_count,
                    "potentially_solved_count": vr.potentially_solved_count,
                    "neutral_count": vr.neutral_count,
                    "already_solved_papers": vr.already_solved_papers or [],
                    "verification_questions": vr.verification_questions or [],
                    "competing_approaches": vr.competing_approaches or [],
                    "alternative_explanations": vr.alternative_explanations or [],
                    "recommended_revised_statement": vr.recommended_revised_statement,
                    "confidence_explanation": vr.confidence_explanation,
                    "outstanding_questions": vr.outstanding_questions or [],
                    "search_queries_used": vr.search_queries_used or [],
                    "search_coverage_notes": vr.search_coverage_notes or [],
                    "limitations": vr.limitations or [],
                    "evidence": evidence_by_report.get(vr.id, []),
                    "created_at": vr.created_at.isoformat() if vr.created_at else None,
                }
                for vr in ver_reports
            ]

            snapshot = None
            if gap.finalized_snapshot_id:
                snap_row = session.get(GapFinalizedSnapshot, gap.finalized_snapshot_id)
                if snap_row:
                    snapshot = _snapshot_payload(snap_row)

            hypotheses = session.scalars(
                select(ResearchHypothesis)
                .where(
                    ResearchHypothesis.project_id == gap.project_id,
                    ResearchHypothesis.owner_id == owner_id,
                    or_(
                        ResearchHypothesis.research_gap_id == gap.id,
                        ResearchHypothesis.source_gap_id == str(gap.id),
                        ResearchHypothesis.source_gap_id == gap.external_gap_key,
                    ),
                )
                .order_by(desc(ResearchHypothesis.created_at))
            ).all()

            sessions_map, pending_counts, rels_map = self._hydrate_gap_extras(session, [gap.id])
            eligibility_map = self._hydrate_snapshot_eligibility_map(session, [gap])
            payload = _gap_payload(
                gap,
                sessions=sessions_map.get(gap.id),
                pending_proposals_count=pending_counts.get(gap.id, 0),
                relationships=rels_map.get(gap.id),
                eligibility=eligibility_map.get(gap.id),
            )
            payload["versions"] = [_gap_version_payload(v) for v in versions]
            payload["decisions"] = [_decision_payload(d) for d in decisions]
            payload["proposals"] = [_proposal_payload(p) for p in proposals]
            payload["verification_reports"] = verification_payloads
            payload["supporting_evidence"] = supporting_evidence
            payload["contradicting_evidence"] = contradicting_evidence
            payload["finalized_snapshot"] = snapshot
            payload["linked_hypotheses"] = [
                {
                    "id": str(h.id),
                    "title": h.title,
                    "status": h.status,
                    "finalized_snapshot_id": str(h.finalized_snapshot_id) if h.finalized_snapshot_id else None,
                    "created_at": h.created_at.isoformat() if h.created_at else None,
                }
                for h in hypotheses
            ]
            return payload

    def start_or_restore_investigation(
        self,
        owner_id: str,
        gap_id: str,
        *,
        force_new_conversation: bool = False,
        web_search_enabled: bool = False,
        title: str | None = None,
    ) -> dict[str, Any]:
        """Select gap, transition into investigating when active, and return persistent conversation + context."""
        with self._session_factory.begin() as session:
            gap = self._get_authorized_gap_row(session, owner_id, gap_id)
            if gap.is_discarded or gap.status == "discarded":
                raise ResearchInputValidationError("Restore a discarded gap before investigating it.")

            from_status = gap.status
            if from_status == "active":
                validate_state_transition(from_status, "investigating")
                gap.previous_status = from_status
                gap.status = "investigating"
                self._record_decision(
                    session,
                    gap=gap,
                    decision_type="start_investigation",
                    from_status=from_status,
                    to_status="investigating",
                    reason="Opened in interactive gap investigation chat",
                    notes="",
                    decided_by=owner_id,
                )

            existing_sess = None
            if not force_new_conversation:
                candidates = session.scalars(
                    select(GapInvestigationSession)
                    .where(
                        GapInvestigationSession.research_gap_id == gap.id,
                        GapInvestigationSession.owner_id == owner_id,
                    )
                    .order_by(desc(GapInvestigationSession.last_activity_at))
                ).all()
                for cand in candidates:
                    conv = session.get(ResearchConversation, cand.conversation_id)
                    if conv is not None and conv.archived_at is None:
                        existing_sess = (cand, conv)
                        break

            is_new_conversation = False
            if existing_sess is not None:
                inv_session, conv = existing_sess
                inv_session.last_activity_at = _utc_now()
                inv_session.active_gap_version_id = gap.current_version_id
                if web_search_enabled and not conv.web_search_enabled:
                    conv.web_search_enabled = True
            else:
                is_new_conversation = True
                conv_title = (title or f"Investigating: {gap.title}")[:200]
                conv = ResearchConversation(
                    owner_id=owner_id,
                    project_id=gap.project_id,
                    scope="project",
                    selected_paper_ids=[],
                    title=conv_title,
                    web_search_enabled=bool(web_search_enabled),
                    research_gap_id=gap.id,
                    gap_version_id=gap.current_version_id,
                )
                session.add(conv)
                session.flush()
                inv_session = GapInvestigationSession(
                    research_gap_id=gap.id,
                    project_id=gap.project_id,
                    owner_id=owner_id,
                    conversation_id=conv.id,
                    active_gap_version_id=gap.current_version_id,
                    status="active",
                    is_primary=True,
                    context_snapshot={
                        "gap_title": gap.title,
                        "gap_version": gap.current_version_number,
                        "status": gap.status,
                    },
                )
                session.add(inv_session)
                session.flush()

                intro = (
                    f"You selected this research gap:\n\n"
                    f"**{gap.title}** (v{gap.current_version_number} · {gap.status.replace('_', ' ')})\n\n"
                    f"{gap.description}\n\n"
                    "Would you like to investigate it further before deciding whether to pursue it?\n"
                    "I can help you understand the gap, verify whether it is genuinely unresolved, "
                    "identify contradictory research, refine or split its scope, or prepare it for finalization."
                )
                msg = ResearchChatMessage(
                    conversation_id=conv.id,
                    role="assistant",
                    content=intro,
                    status="completed",
                    metadata_json={
                        "kind": "gap_investigation_intro",
                        "research_gap_id": str(gap.id),
                        "gap_version_id": str(gap.current_version_id) if gap.current_version_id else None,
                        "gap_version_number": gap.current_version_number,
                        "interactive_actions": allowed_actions_for_state(gap.status),
                    },
                )
                session.add(msg)

            session.flush()
            conversation_id = str(conv.id)
            conversation_dict = {
                "id": conversation_id,
                "project_id": str(conv.project_id),
                "scope": conv.scope,
                "selected_paper_ids": conv.selected_paper_ids or [],
                "title": conv.title,
                "web_search_enabled": bool(conv.web_search_enabled),
                "research_gap_id": str(gap.id),
                "gap_version_id": str(gap.current_version_id) if gap.current_version_id else None,
                "created_at": conv.created_at.isoformat() if conv.created_at else None,
                "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
            }

        detail = self.get_gap_detail(owner_id, gap_id)
        return {
            "gap": detail,
            "conversation": conversation_dict,
            "is_new_conversation": is_new_conversation,
        }

    def get_active_gap_context_for_conversation(self, owner_id: str, conversation_id: str) -> dict[str, Any] | None:
        """Return bounded gap context if the conversation is a gap-investigation session."""
        conv_uuid = _maybe_uuid(conversation_id)
        if conv_uuid is None:
            return None
        with self._session_factory() as session:
            inv = session.scalar(
                select(GapInvestigationSession).where(
                    GapInvestigationSession.conversation_id == conv_uuid,
                    GapInvestigationSession.owner_id == owner_id,
                )
            )
            gap_uuid = inv.research_gap_id if inv else None
            if gap_uuid is None:
                conv = session.get(ResearchConversation, conv_uuid)
                if conv and conv.owner_id == owner_id:
                    gap_uuid = conv.research_gap_id
            if gap_uuid is None:
                return None
        detail = self.get_gap_detail(owner_id, str(gap_uuid))
        # Return bounded summary context to avoid bloating LLM prompts.
        return {
            "id": detail["id"],
            "external_gap_key": detail["external_gap_key"],
            "title": detail["title"],
            "description": detail["description"],
            "research_question": detail["research_question"],
            "primary_dimension": detail["primary_dimension"],
            "status": detail["status"],
            "verification_status": detail["verification_status"],
            "current_version_id": detail["current_version_id"],
            "current_version_number": detail["current_version_number"],
            "finalized": detail["finalized"],
            "finalized_snapshot_id": detail["finalized_snapshot_id"],
            "originating_papers": detail["originating_papers"][:10],
            "evidence_summary": detail["evidence_summary"][:6],
            "known_limitations": detail["known_limitations"][:6],
            "unresolved_assumptions": detail["unresolved_assumptions"][:6],
            "supporting_evidence": detail["supporting_evidence"][:6],
            "contradicting_evidence": detail["contradicting_evidence"][:6],
            "latest_verification_report": detail["verification_reports"][0] if detail["verification_reports"] else None,
            "recent_decisions": detail["decisions"][:5],
            "pending_proposals": [p for p in detail["proposals"] if p["status"] == "pending"][:5],
        }

    def begin_verification(self, owner_id: str, gap_id: str) -> str:
        """Ensure an active gap enters 'investigating' before running verification (without auto-verifying)."""
        with self._session_factory.begin() as session:
            gap = self._get_authorized_gap_row(session, owner_id, gap_id)
            if gap.is_discarded or gap.status == "discarded":
                raise ResearchInputValidationError("Restore a discarded gap before verifying it.")
            prev = gap.status
            if prev == "active":
                validate_state_transition(prev, "investigating")
                gap.previous_status = prev
                gap.status = "investigating"
                session.flush()
            return prev

    def save_verification_result(
        self,
        owner_id: str,
        gap_id: str,
        report: dict[str, Any],
        *,
        mode: str = "combined",
        previous_status_before_run: str | None = None,
    ) -> dict[str, Any]:
        with self._session_factory.begin() as session:
            gap = self._get_authorized_gap_row(session, owner_id, gap_id)
            ver_row = GapVerificationReport(
                project_id=gap.project_id,
                owner_id=owner_id,
                gap_id=gap.external_gap_key,
                research_gap_id=gap.id,
                gap_version_id=gap.current_version_id,
                verification_mode=mode,
                gap_title=gap.title,
                gap_description=gap.description,
                source_gap_report_id=gap.source_gap_report_id,
                verification_status=str(report.get("verification_status") or "inconclusive"),
                novelty_verdict=str(report.get("novelty_verdict") or "requires_further_verification"),
                summary=str(report.get("summary") or ""),
                supporting_count=int(report.get("supporting_count") or 0),
                contradicting_count=int(report.get("contradicting_count") or 0),
                potentially_solved_count=int(report.get("potentially_solved_count") or 0),
                neutral_count=int(report.get("neutral_count") or 0),
                already_solved_papers=list(report.get("already_solved_papers") or []),
                verification_questions=list(report.get("verification_questions") or []),
                competing_approaches=list(report.get("competing_approaches") or []),
                alternative_explanations=list(report.get("alternative_explanations") or []),
                recommended_revised_statement=report.get("recommended_revised_statement"),
                confidence_explanation=str(report.get("confidence_explanation") or ""),
                outstanding_questions=list(report.get("outstanding_questions") or []),
                search_queries_used=list(report.get("search_queries_used") or []),
                search_coverage_notes=list(report.get("search_coverage_notes") or []),
                limitations=list(report.get("limitations") or []),
            )
            session.add(ver_row)
            session.flush()

            for item in report.get("evidence") or []:
                session.add(
                    GapEvidence(
                        verification_report_id=ver_row.id,
                        project_id=gap.project_id,
                        owner_id=owner_id,
                        source_title=str(item.get("source_title") or "Untitled source")[:500],
                        source_identifier_or_url=str(item.get("source_identifier_or_url") or "unknown")[:1000],
                        publication_date=item.get("publication_date"),
                        retrieval_date=str(item.get("retrieval_date") or _utc_now().isoformat())[:64],
                        evidence_type=str(item.get("evidence_type") or "external_web")[:40],
                        classification=str(item.get("classification") or "neutral")[:40],
                        explanation=str(item.get("explanation") or ""),
                        confidence=str(item.get("confidence") or "medium")[:20],
                        limitations=str(item.get("limitations") or "Verification excerpt only."),
                    )
                )

            gap.latest_verification_report_id = ver_row.id
            gap.last_verification_status = ver_row.verification_status
            gap.supporting_evidence_count = ver_row.supporting_count
            gap.contradicting_evidence_count = ver_row.contradicting_count + ver_row.potentially_solved_count

            from_st = gap.status
            # Verification completion updates the report result only; lifecycle stays 'investigating'
            # until explicit researcher approval promotes it to 'verified'.
            if from_st == "active":
                validate_state_transition(from_st, "investigating")
                gap.previous_status = previous_status_before_run or from_st
                gap.status = "investigating"

            self._record_decision(
                session,
                gap=gap,
                decision_type=f"verify_{mode}",
                from_status=from_st,
                to_status=gap.status,
                reason=f"Verification mode '{mode}' finished ({ver_row.verification_status})",
                notes=ver_row.summary[:500],
                decided_by=owner_id,
                metadata={"verification_report_id": str(ver_row.id), "mode": mode},
            )
            report_id = str(ver_row.id)
        detail = self.get_gap_detail(owner_id, gap_id)
        saved_report = next((r for r in detail["verification_reports"] if r["id"] == report_id), None)
        return {"gap": detail, "verification_report": saved_report}

    def create_proposal(
        self,
        owner_id: str,
        gap_id: str | None,
        project_ref: str,
        *,
        proposal_type: str,
        payload: dict[str, Any],
        rationale: str = "",
        proposed_by: str = "assistant",
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        project = self.resolve_project(owner_id, project_ref)
        with self._session_factory.begin() as session:
            gap_uuid = None
            if gap_id:
                gap = self._get_authorized_gap_row(session, owner_id, gap_id)
                gap_uuid = gap.id
                if gap.status == "active":
                    validate_state_transition("active", "investigating")
                    gap.previous_status = "active"
                    gap.status = "investigating"
            prop = GapProposal(
                research_gap_id=gap_uuid,
                project_id=_uuid(project["id"]),
                owner_id=owner_id,
                conversation_id=_maybe_uuid(conversation_id),
                proposal_type=proposal_type,
                status="pending",
                proposal_payload=payload,
                rationale=rationale,
                proposed_by=proposed_by,
            )
            session.add(prop)
            session.flush()
            return _proposal_payload(prop)

    def apply_gap_edit(
        self,
        owner_id: str,
        gap_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
        research_question: str | None = None,
        primary_dimension: str | None = None,
        known_limitations: list[str] | None = None,
        unresolved_assumptions: list[str] | None = None,
        change_reason: str = "Researcher updated gap scope",
        proposal_id: str | None = None,
    ) -> dict[str, Any]:
        """Create an immutable new gap version while preserving all history."""
        with self._session_factory.begin() as session:
            gap = self._get_authorized_gap_row(session, owner_id, gap_id)
            if gap.is_discarded:
                raise ResearchInputValidationError("Cannot edit a discarded gap without restoring it first.")

            from_status = gap.status
            if title is not None and title.strip():
                gap.title = title.strip()[:400]
            if description is not None and description.strip():
                gap.description = description.strip()
            if research_question is not None:
                gap.research_question = research_question.strip()
            if primary_dimension is not None and primary_dimension.strip():
                gap.primary_dimension = primary_dimension.strip()[:100]
            if known_limitations is not None:
                gap.known_limitations = list(known_limitations)
            if unresolved_assumptions is not None:
                gap.unresolved_assumptions = list(unresolved_assumptions)

            next_version = gap.current_version_number + 1
            ver = self._create_version(
                session,
                gap=gap,
                version_number=next_version,
                change_type="edit",
                change_reason=change_reason or "Gap edited",
                changed_by=owner_id,
                verification_report_id=gap.latest_verification_report_id,
            )

            # Verified gaps must re-confirm if edited cleanly in a new version
            if from_status == "verified":
                validate_state_transition("verified", "investigating")
                gap.previous_status = "verified"
                gap.status = "investigating"
                gap.finalized_snapshot_id = None
                gap.finalized_at = None
                gap.finalized_by = None
            elif from_status == "active":
                validate_state_transition("active", "investigating")
                gap.previous_status = "active"
                gap.status = "investigating"

            if proposal_id:
                prop = session.get(GapProposal, _maybe_uuid(proposal_id))
                if prop and prop.owner_id == owner_id:
                    prop.status = "approved"
                    prop.resolved_by = owner_id
                    prop.resolved_at = _utc_now()

            self._record_decision(
                session,
                gap=gap,
                decision_type="edit_approved",
                from_status=from_status,
                to_status=gap.status,
                reason=change_reason or "Edited gap",
                notes=f"Created version v{next_version}",
                decided_by=owner_id,
                metadata={"version_id": str(ver.id), "version_number": next_version},
            )

            # Keep open sessions synced to latest active version pointer
            for sess_row in session.scalars(
                select(GapInvestigationSession).where(GapInvestigationSession.research_gap_id == gap.id)
            ).all():
                sess_row.active_gap_version_id = ver.id
                sess_row.last_activity_at = _utc_now()

        return self.get_gap_detail(owner_id, gap_id)

    def apply_gap_split(
        self,
        owner_id: str,
        parent_gap_id: str,
        children: list[dict[str, Any]],
        *,
        rationale: str = "",
        proposal_id: str | None = None,
    ) -> dict[str, Any]:
        if len(children) < 2:
            raise ResearchInputValidationError("Splitting a gap requires at least two proposed child gaps.")
        with self._session_factory.begin() as session:
            parent = self._get_authorized_gap_row(session, owner_id, parent_gap_id)
            if parent.is_discarded:
                raise ResearchInputValidationError("Cannot split a discarded gap.")

            created_children: list[UUID] = []
            for idx, child_data in enumerate(children, start=1):
                child = ResearchGap(
                    project_id=parent.project_id,
                    owner_id=owner_id,
                    external_gap_key=f"{parent.external_gap_key}-SPLIT-{idx}",
                    source_gap_report_id=parent.source_gap_report_id,
                    title=str(child_data["title"]).strip()[:400],
                    description=str(child_data["description"]).strip(),
                    research_question=str(child_data.get("research_question") or "").strip(),
                    primary_dimension=str(child_data.get("primary_dimension") or parent.primary_dimension)[:100],
                    gap_origin="split_from_parent",
                    confidence=parent.confidence,
                    why_it_matters=parent.why_it_matters,
                    originating_papers=list(parent.originating_papers or []),
                    source_paper_ids=list(parent.source_paper_ids or []),
                    status="active",
                )
                session.add(child)
                session.flush()
                self._create_version(
                    session,
                    gap=child,
                    version_number=1,
                    change_type="split",
                    change_reason=f"Split from gap '{parent.title}': {rationale}",
                    changed_by=owner_id,
                )
                session.add(
                    GapRelationship(
                        project_id=parent.project_id,
                        owner_id=owner_id,
                        source_gap_id=parent.id,
                        target_gap_id=child.id,
                        relationship_type="split_child",
                        rationale=rationale or "Split into independent research problem",
                        created_by=owner_id,
                    )
                )
                self._record_decision(
                    session,
                    gap=child,
                    decision_type="created_from_split",
                    from_status="none",
                    to_status="active",
                    reason=rationale or "Created from parent split",
                    notes=f"Parent gap: {parent.id}",
                    decided_by=owner_id,
                )
                created_children.append(child.id)

            from_status = parent.status
            if from_status == "active":
                validate_state_transition("active", "investigating")
                parent.previous_status = "active"
                parent.status = "investigating"

            if proposal_id:
                prop = session.get(GapProposal, _maybe_uuid(proposal_id))
                if prop and prop.owner_id == owner_id:
                    prop.status = "approved"
                    prop.resolved_by = owner_id
                    prop.resolved_at = _utc_now()

            self._record_decision(
                session,
                gap=parent,
                decision_type="split_approved",
                from_status=from_status,
                to_status=parent.status,
                reason=rationale or "Split into child gaps",
                notes=f"Created {len(created_children)} child gaps",
                decided_by=owner_id,
                metadata={"child_gap_ids": [str(cid) for cid in created_children]},
            )

        return {
            "parent": self.get_gap_detail(owner_id, parent_gap_id),
            "children": [self.get_gap_detail(owner_id, str(cid)) for cid in created_children],
        }

    def create_related_gap(
        self,
        owner_id: str,
        project_ref: str,
        *,
        source_gap_id: str | None = None,
        title: str,
        description: str,
        research_question: str = "",
        primary_dimension: str = "general",
        relationship_type: str = "related_to",
        rationale: str = "",
        proposal_id: str | None = None,
    ) -> dict[str, Any]:
        if not title.strip() or not description.strip():
            raise ResearchInputValidationError("Related gap title and description are required.")
        project = self.resolve_project(owner_id, project_ref)
        project_uuid = _uuid(project["id"])
        with self._session_factory.begin() as session:
            source_gap = self._get_authorized_gap_row(session, owner_id, source_gap_id) if source_gap_id else None
            new_gap = ResearchGap(
                project_id=project_uuid,
                owner_id=owner_id,
                external_gap_key=f"REL-{str(source_gap.external_gap_key if source_gap else 'PROJ')[:40]}-{_utc_now().strftime('%H%M%S')}",
                source_gap_report_id=source_gap.source_gap_report_id if source_gap else None,
                title=title.strip()[:400],
                description=description.strip(),
                research_question=research_question.strip(),
                primary_dimension=primary_dimension.strip()[:100] or "general",
                gap_origin="researcher_or_agent_proposed",
                confidence="medium",
                originating_papers=list(source_gap.originating_papers or []) if source_gap else [],
                source_paper_ids=list(source_gap.source_paper_ids or []) if source_gap else [],
                status="active",
            )
            session.add(new_gap)
            session.flush()
            self._create_version(
                session,
                gap=new_gap,
                version_number=1,
                change_type="initial_discovery",
                change_reason=rationale or "Created during gap investigation",
                changed_by=owner_id,
            )
            if source_gap is not None:
                session.add(
                    GapRelationship(
                        project_id=project_uuid,
                        owner_id=owner_id,
                        source_gap_id=source_gap.id,
                        target_gap_id=new_gap.id,
                        relationship_type=relationship_type or "related_to",
                        rationale=rationale or "Proposed related research gap",
                        created_by=owner_id,
                    )
                )
                if source_gap.status == "active":
                    validate_state_transition("active", "investigating")
                    source_gap.previous_status = "active"
                    source_gap.status = "investigating"
            if proposal_id:
                prop = session.get(GapProposal, _maybe_uuid(proposal_id))
                if prop and prop.owner_id == owner_id:
                    prop.status = "approved"
                    prop.resolved_by = owner_id
                    prop.resolved_at = _utc_now()
            self._record_decision(
                session,
                gap=new_gap,
                decision_type="created_related_gap",
                from_status="none",
                to_status="active",
                reason=rationale or "Created new related gap",
                notes="",
                decided_by=owner_id,
            )
            created_id = str(new_gap.id)
        return self.get_gap_detail(owner_id, created_id)

    def reject_proposal(self, owner_id: str, proposal_id: str, *, reason: str = "") -> dict[str, Any]:
        with self._session_factory.begin() as session:
            prop = session.get(GapProposal, _maybe_uuid(proposal_id))
            if prop is None:
                raise AnalysisNotFoundError("Gap proposal was not found.")
            _authorize_row(owner_id, prop.owner_id, str(prop.project_id), str(prop.id))
            prop.status = "rejected"
            prop.resolved_by = owner_id
            prop.resolved_at = _utc_now()
            if prop.research_gap_id:
                gap = session.get(ResearchGap, prop.research_gap_id)
                if gap:
                    self._record_decision(
                        session,
                        gap=gap,
                        decision_type="proposal_rejected",
                        from_status=gap.status,
                        to_status=gap.status,
                        reason=reason or "Proposal rejected by researcher",
                        notes=prop.proposal_type,
                        decided_by=owner_id,
                    )
            return _proposal_payload(prop)

    def return_to_active(self, owner_id: str, gap_id: str, *, reason: str = "") -> dict[str, Any]:
        with self._session_factory.begin() as session:
            gap = self._get_authorized_gap_row(session, owner_id, gap_id)
            from_status = gap.status
            validate_state_transition(from_status, "active")
            gap.previous_status = from_status
            gap.status = "active"
            self._record_decision(
                session,
                gap=gap,
                decision_type="return_to_active",
                from_status=from_status,
                to_status="active",
                reason=reason or "Returned gap to active state",
                notes="",
                decided_by=owner_id,
            )
        return self.get_gap_detail(owner_id, gap_id)

    def reopen_gap(self, owner_id: str, gap_id: str, *, reason: str = "") -> dict[str, Any]:
        with self._session_factory.begin() as session:
            gap = self._get_authorized_gap_row(session, owner_id, gap_id)
            if gap.is_discarded or gap.status == "discarded":
                raise ResearchInputValidationError("Use restore to recover a discarded gap.")
            from_status = gap.status
            validate_state_transition(from_status, "investigating")
            gap.previous_status = from_status
            gap.status = "investigating"
            # Reopening requires a fresh approval/snapshot for subsequent development
            # while leaving existing historical GapFinalizedSnapshot rows intact.
            gap.finalized_snapshot_id = None
            gap.finalized_at = None
            gap.finalized_by = None
            self._record_decision(
                session,
                gap=gap,
                decision_type="reopen",
                from_status=from_status,
                to_status="investigating",
                reason=reason or "Reopened for investigation",
                notes="",
                decided_by=owner_id,
            )
        return self.get_gap_detail(owner_id, gap_id)

    def discard_gap(self, owner_id: str, gap_id: str, *, reason: str = "", notes: str = "") -> dict[str, Any]:
        """Soft-delete a gap from active consideration while preserving full history."""
        with self._session_factory.begin() as session:
            gap = self._get_authorized_gap_row(session, owner_id, gap_id)
            from_status = gap.status
            validate_state_transition(from_status, "discarded")
            gap.previous_status = from_status
            gap.status = "discarded"
            gap.is_discarded = True
            gap.discarded_at = _utc_now()
            gap.discarded_by = owner_id
            gap.discard_reason = reason.strip() or "Discarded by researcher"
            gap.finalized_snapshot_id = None
            self._record_decision(
                session,
                gap=gap,
                decision_type="discard",
                from_status=from_status,
                to_status="discarded",
                reason=gap.discard_reason,
                notes=notes,
                decided_by=owner_id,
            )
        return self.get_gap_detail(owner_id, gap_id)

    def restore_gap(self, owner_id: str, gap_id: str, *, reason: str = "") -> dict[str, Any]:
        """Restore a soft-deleted gap back to 'active' while preserving full audit history."""
        with self._session_factory.begin() as session:
            gap = self._get_authorized_gap_row(session, owner_id, gap_id)
            if not gap.is_discarded and gap.status != "discarded":
                raise ResearchInputValidationError("Research gap is not discarded.")
            target = validate_state_transition("discarded", "active")
            gap.is_discarded = False
            gap.status = target
            gap.discard_reason = ""
            gap.discarded_at = None
            gap.discarded_by = None
            gap.previous_status = "discarded"
            self._record_decision(
                session,
                gap=gap,
                decision_type="restore",
                from_status="discarded",
                to_status=target,
                reason=reason or "Restored discarded gap to active",
                notes="",
                decided_by=owner_id,
            )
        return self.get_gap_detail(owner_id, gap_id)

    def finalize_gap(
        self,
        owner_id: str,
        gap_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
        research_question: str | None = None,
        known_limitations: list[str] | None = None,
        unresolved_assumptions: list[str] | None = None,
        final_notes: str = "",
        confirmed: bool = True,
    ) -> dict[str, Any]:
        """Atomically create an immutable approved snapshot and promote gap status to 'verified'."""
        if not confirmed:
            raise ResearchInputValidationError("Explicit researcher confirmation is required to approve a verified gap.")
        already_finalized = False
        with self._session_factory.begin() as session:
            gap = self._get_authorized_gap_row(session, owner_id, gap_id)
            if gap.is_discarded or gap.status == "discarded":
                raise ResearchInputValidationError("Restore a discarded research gap before approving it.")

            from_status = gap.status
            validate_state_transition(from_status, "verified")

            changed = False
            if title is not None and title.strip() and title.strip() != gap.title:
                gap.title = title.strip()[:400]
                changed = True
            if description is not None and description.strip() and description.strip() != gap.description:
                gap.description = description.strip()
                changed = True
            if research_question is not None and research_question.strip() != gap.research_question:
                gap.research_question = research_question.strip()
                changed = True
            if known_limitations is not None and list(known_limitations) != list(gap.known_limitations or []):
                gap.known_limitations = list(known_limitations)
                changed = True
            if unresolved_assumptions is not None and list(unresolved_assumptions) != list(gap.unresolved_assumptions or []):
                gap.unresolved_assumptions = list(unresolved_assumptions)
                changed = True

            # Idempotent guard: repeated approval on an intact verified+snapshotted gap returns existing snapshot.
            if from_status == "verified" and gap.finalized_snapshot_id and not changed:
                existing_snap = session.get(GapFinalizedSnapshot, gap.finalized_snapshot_id)
                try:
                    VerifiedGapEligibilityService.verify_snapshot_integrity(
                        gap=gap,
                        snapshot=existing_snap,
                        expected_snapshot_id=str(gap.finalized_snapshot_id),
                    )
                    already_finalized = True
                except ResearchInputValidationError:
                    # Corrupted or mismatched snapshot; allow creating a repaired approved snapshot.
                    already_finalized = False

            if not already_finalized:
                if changed or gap.current_version_id is None:
                    ver = self._create_version(
                        session,
                        gap=gap,
                        version_number=gap.current_version_number + 1,
                        change_type="finalization_lock",
                        change_reason=final_notes or "Finalized approved research gap",
                        changed_by=owner_id,
                        verification_report_id=gap.latest_verification_report_id,
                        is_finalized_snapshot=True,
                    )
                else:
                    ver = session.get(ResearchGapVersion, gap.current_version_id)
                    if ver is None:
                        raise ResearchInputValidationError("Cannot approve verified gap without a valid gap version.")
                    ver.is_finalized_snapshot = True

                ver_reports = session.scalars(
                    select(GapVerificationReport)
                    .where(
                        GapVerificationReport.project_id == gap.project_id,
                        GapVerificationReport.owner_id == owner_id,
                        or_(
                            GapVerificationReport.research_gap_id == gap.id,
                            GapVerificationReport.gap_id == str(gap.id),
                            GapVerificationReport.gap_id == gap.external_gap_key,
                        ),
                    )
                    .order_by(desc(GapVerificationReport.created_at))
                ).all()
                report_ids = [str(r.id) for r in ver_reports]
                supporting_evidence: list[dict[str, Any]] = []
                contradicting_evidence: list[dict[str, Any]] = []
                if ver_reports:
                    for ev in session.scalars(
                        select(GapEvidence).where(GapEvidence.verification_report_id.in_([r.id for r in ver_reports]))
                    ).all():
                        entry = {
                            "source_title": ev.source_title,
                            "source_identifier_or_url": ev.source_identifier_or_url,
                            "classification": ev.classification,
                            "explanation": ev.explanation,
                        }
                        if ev.classification == "supporting":
                            supporting_evidence.append(entry)
                        elif ev.classification in {"contradicting", "potentially_solved"}:
                            contradicting_evidence.append(entry)

                snap_core = {
                    "research_gap_id": str(gap.id),
                    "gap_version_id": str(ver.id),
                    "title": gap.title,
                    "description": gap.description,
                    "research_question": gap.research_question,
                    "primary_dimension": gap.primary_dimension,
                    "originating_papers": list(gap.originating_papers or []),
                    "supporting_evidence": supporting_evidence or list(gap.evidence_summary or []),
                    "contradicting_evidence": contradicting_evidence,
                    "verification_report_ids": report_ids,
                    "known_limitations": list(gap.known_limitations or []),
                    "unresolved_assumptions": list(gap.unresolved_assumptions or []),
                    "final_notes": final_notes,
                }
                now = _utc_now()
                snapshot = GapFinalizedSnapshot(
                    research_gap_id=gap.id,
                    gap_version_id=ver.id,
                    project_id=gap.project_id,
                    owner_id=owner_id,
                    title=gap.title,
                    description=gap.description,
                    research_question=gap.research_question,
                    primary_dimension=gap.primary_dimension,
                    originating_papers=list(gap.originating_papers or []),
                    supporting_evidence=supporting_evidence or list(gap.evidence_summary or []),
                    contradicting_evidence=contradicting_evidence,
                    verification_report_ids=report_ids,
                    known_limitations=list(gap.known_limitations or []),
                    unresolved_assumptions=list(gap.unresolved_assumptions or []),
                    final_notes=final_notes,
                    approved_by=owner_id,
                    content_checksum=_snapshot_checksum(snap_core),
                    immutable_locked=True,
                    approved_at=now,
                )
                session.add(snapshot)
                session.flush()

                # Verify immutable snapshot integrity inside the transaction before promoting gap status.
                VerifiedGapEligibilityService.verify_snapshot_integrity(
                    gap=gap,
                    snapshot=snapshot,
                    expected_snapshot_id=str(snapshot.id),
                )

                gap.previous_status = from_status
                gap.status = "verified"
                gap.finalized_snapshot_id = snapshot.id
                gap.finalized_at = now
                gap.finalized_by = owner_id
                gap.decision_reason = final_notes or "Verified and approved by researcher"

                self._record_decision(
                    session,
                    gap=gap,
                    decision_type="finalize",
                    from_status=from_status,
                    to_status="verified",
                    reason=gap.decision_reason,
                    notes=f"Immutable snapshot {snapshot.id}",
                    decided_by=owner_id,
                    metadata={"snapshot_id": str(snapshot.id), "checksum": snapshot.content_checksum},
                )

        return self.get_gap_detail(owner_id, gap_id)

    def assert_finalized_for_development(self, owner_id: str, gap_id: str) -> dict[str, Any]:
        detail = self.get_gap_detail(owner_id, gap_id)
        assert_development_eligible(detail)
        return detail
