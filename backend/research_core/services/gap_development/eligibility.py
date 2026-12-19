"""Central verified-gap snapshot eligibility & provenance integrity verification."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import desc, inspect, or_, select

from database.models.gap_investigation import (
    GapFinalizedSnapshot,
    ResearchGap,
    ResearchGapVersion,
)
from database.models.research_lifecycle import GapEvidence, GapVerificationReport
from database.session import SessionLocal
from research_core.exceptions import (
    AnalysisNotFoundError,
    ResearchInputValidationError,
)
from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)

_HEX_64_RE = re.compile(r"^[0-9a-f]{64}$")

DEVELOPMENT_STAGES: tuple[str, ...] = (
    "hypothesis",
    "solution_design",
    "methodology",
    "architecture",
    "experiment_planning",
    "implementation",
    "evaluation",
    "completed",
)

STAGE_SEQUENCE: tuple[str, ...] = DEVELOPMENT_STAGES[:-1]


def default_stage_statuses() -> dict[str, str]:
    return {
        "hypothesis": "in_progress",
        "solution_design": "not_started",
        "methodology": "not_started",
        "architecture": "not_started",
        "experiment_planning": "not_started",
        "implementation": "not_started",
        "evaluation": "not_started",
    }


def compute_snapshot_checksum(snap_core: dict[str, Any]) -> str:
    """Deterministic SHA-256 checksum over the canonical immutable snapshot payload."""
    encoded = json.dumps(
        snap_core,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def snapshot_core_from_row(snap: GapFinalizedSnapshot) -> dict[str, Any]:
    """Reconstruct the exact canonical payload covered by `content_checksum`."""
    return {
        "research_gap_id": str(snap.research_gap_id),
        "gap_version_id": str(snap.gap_version_id) if snap.gap_version_id else None,
        "title": snap.title,
        "description": snap.description,
        "research_question": snap.research_question,
        "primary_dimension": snap.primary_dimension,
        "originating_papers": list(snap.originating_papers or []),
        "supporting_evidence": list(snap.supporting_evidence or []),
        "contradicting_evidence": list(snap.contradicting_evidence or []),
        "verification_report_ids": list(snap.verification_report_ids or []),
        "known_limitations": list(snap.known_limitations or []),
        "unresolved_assumptions": list(snap.unresolved_assumptions or []),
        "final_notes": snap.final_notes,
    }


def _maybe_uuid(value: Any) -> UUID | None:
    if not value:
        return None
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


@dataclass(frozen=True)
class EligibleGapBundle:
    gap_id: str
    project_id: str
    owner_id: str
    external_gap_key: str
    gap_version_id: str | None
    gap_version_number: int
    finalized_snapshot_id: str
    snapshot_digest: str
    snapshot: dict[str, Any]
    gap_summary: dict[str, Any]
    verification_reports: list[dict[str, Any]]


class VerifiedGapEligibilityService:
    """Single source of truth enforcing all 8 development-eligibility rules."""

    def __init__(self, session_factory=SessionLocal) -> None:
        self._session_factory = session_factory

    @staticmethod
    def verify_snapshot_integrity(
        *,
        gap: ResearchGap,
        snapshot: GapFinalizedSnapshot | None,
        expected_snapshot_id: str | None = None,
    ) -> str:
        """Validate snapshot ownership, immutability lock, approval metadata, and SHA-256 digest."""
        if snapshot is None:
            raise ResearchInputValidationError(
                "Approved immutable snapshot was not found for this verified research gap."
            )
        if expected_snapshot_id and str(snapshot.id) != str(expected_snapshot_id):
            raise ResearchInputValidationError(
                "Snapshot mismatch: requested snapshot does not match the gap's active approved snapshot."
            )
        if snapshot.research_gap_id != gap.id:
            raise ResearchInputValidationError(
                "Snapshot ownership violation: snapshot does not belong to this research gap."
            )
        if snapshot.project_id != gap.project_id or snapshot.owner_id != gap.owner_id:
            raise ResearchInputValidationError(
                "Snapshot project/owner mismatch: snapshot does not match the gap's project or owner."
            )
        if not bool(snapshot.immutable_locked):
            raise ResearchInputValidationError(
                "Approved snapshot must be immutably locked before entering research development."
            )
        if not str(snapshot.approved_by or "").strip() or snapshot.approved_at is None:
            raise ResearchInputValidationError(
                "Approved snapshot is missing required approval metadata (approved_by / approved_at)."
            )
        stored_digest = str(snapshot.content_checksum or "").strip().lower()
        if not _HEX_64_RE.match(stored_digest):
            raise ResearchInputValidationError(
                "Approved snapshot has an invalid or malformed SHA-256 digest."
            )
        computed_digest = compute_snapshot_checksum(snapshot_core_from_row(snapshot))
        if not hmac.compare_digest(computed_digest, stored_digest):
            raise ResearchInputValidationError(
                "Snapshot integrity check failed: approved snapshot content no longer matches its checksum."
            )
        return stored_digest

    def verify_gap_eligible_for_development(
        self,
        owner_id: str,
        gap_id: str,
        *,
        project_id: str | None = None,
        expected_snapshot_id: str | None = None,
    ) -> EligibleGapBundle:
        """Enforce all 8 mandatory backend eligibility preconditions before allowing development."""
        parsed_gap_id = _maybe_uuid(gap_id)
        if parsed_gap_id is None:
            raise ResearchInputValidationError("Invalid research gap ID.")

        with self._session_factory() as session:
            gap = session.get(ResearchGap, parsed_gap_id)
            if gap is None:
                raise AnalysisNotFoundError("Research gap was not found.")

            # 2. Ownership & project boundary enforcement
            ctx = OwnershipContext(
                owner_id=owner_id,
                project_id=str(gap.project_id),
                scope="project",
            )
            authorize_resource_access(
                ctx,
                ResourceOwnershipRecord(
                    resource_id=str(gap.id),
                    resource_type="project",
                    owner_id=gap.owner_id,
                    project_id=str(gap.project_id),
                ),
            )
            if project_id and str(gap.project_id) != str(project_id):
                raise ResearchInputValidationError(
                    "Research gap does not belong to the specified project."
                )

            # 3. Canonical lifecycle status must be verified & not discarded
            if gap.is_discarded or gap.status == "discarded":
                raise ResearchInputValidationError(
                    "Discarded research gaps cannot enter hypothesis and model development."
                )
            if gap.status != "verified":
                raise ResearchInputValidationError(
                    f"Only verified research gaps with an approved immutable snapshot can enter development "
                    f"(current status: '{gap.status}')."
                )

            # 4-8. Approved snapshot presence, ownership, immutability & digest verification
            if not gap.finalized_snapshot_id:
                raise ResearchInputValidationError(
                    "Verified research gap is missing an approved immutable snapshot."
                )
            snap = session.get(GapFinalizedSnapshot, gap.finalized_snapshot_id)
            digest = self.verify_snapshot_integrity(
                gap=gap,
                snapshot=snap,
                expected_snapshot_id=expected_snapshot_id,
            )
            assert snap is not None

            ver_row = (
                session.get(ResearchGapVersion, snap.gap_version_id)
                if snap.gap_version_id
                else None
            )
            version_number = ver_row.version_number if ver_row else int(gap.current_version_number or 1)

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
            ev_by_report: dict[UUID, list[dict[str, Any]]] = {rid: [] for rid in report_ids}
            if report_ids:
                for ev in session.scalars(
                    select(GapEvidence).where(GapEvidence.verification_report_id.in_(report_ids))
                ).all():
                    ev_by_report[ev.verification_report_id].append(
                        {
                            "id": str(ev.id),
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
                    )

            verification_payloads = [
                {
                    "id": str(vr.id),
                    "verification_mode": vr.verification_mode,
                    "verification_status": vr.verification_status,
                    "novelty_verdict": vr.novelty_verdict,
                    "summary": vr.summary,
                    "supporting_count": vr.supporting_count,
                    "contradicting_count": vr.contradicting_count,
                    "potentially_solved_count": vr.potentially_solved_count,
                    "neutral_count": vr.neutral_count,
                    "already_solved_papers": vr.already_solved_papers or [],
                    "competing_approaches": vr.competing_approaches or [],
                    "alternative_explanations": vr.alternative_explanations or [],
                    "confidence_explanation": vr.confidence_explanation,
                    "limitations": vr.limitations or [],
                    "evidence": ev_by_report.get(vr.id, []),
                    "created_at": vr.created_at.isoformat() if vr.created_at else None,
                }
                for vr in ver_reports
            ]

            snapshot_dict = {
                "id": str(snap.id),
                "research_gap_id": str(snap.research_gap_id),
                "gap_version_id": str(snap.gap_version_id),
                "gap_version_number": version_number,
                "project_id": str(snap.project_id),
                "title": snap.title,
                "description": snap.description,
                "research_question": snap.research_question,
                "primary_dimension": snap.primary_dimension,
                "originating_papers": list(snap.originating_papers or []),
                "supporting_evidence": list(snap.supporting_evidence or []),
                "contradicting_evidence": list(snap.contradicting_evidence or []),
                "verification_report_ids": list(snap.verification_report_ids or []),
                "known_limitations": list(snap.known_limitations or []),
                "unresolved_assumptions": list(snap.unresolved_assumptions or []),
                "final_notes": snap.final_notes,
                "approved_by": snap.approved_by,
                "content_checksum": digest,
                "immutable_locked": True,
                "approved_at": snap.approved_at.isoformat() if snap.approved_at else None,
            }

            gap_summary = {
                "id": str(gap.id),
                "external_gap_key": gap.external_gap_key,
                "status": gap.status,
                "verification_status": gap.last_verification_status,
                "why_it_matters": gap.why_it_matters,
                "confidence": gap.confidence,
                "primary_dimension": gap.primary_dimension,
                "supporting_evidence_count": gap.supporting_evidence_count,
                "contradicting_evidence_count": gap.contradicting_evidence_count,
                "latest_verification_report_id": str(gap.latest_verification_report_id)
                if gap.latest_verification_report_id
                else None,
            }

            return EligibleGapBundle(
                gap_id=str(gap.id),
                project_id=str(gap.project_id),
                owner_id=gap.owner_id,
                external_gap_key=gap.external_gap_key,
                gap_version_id=str(snap.gap_version_id) if snap.gap_version_id else None,
                gap_version_number=version_number,
                finalized_snapshot_id=str(snap.id),
                snapshot_digest=digest,
                snapshot=snapshot_dict,
                gap_summary=gap_summary,
                verification_reports=verification_payloads,
            )

    def verify_optional_gap_reference(
        self,
        owner_id: str,
        project_id: str,
        *,
        research_gap_id: str | None = None,
        finalized_snapshot_id: str | None = None,
        source_gap_id: str | None = None,
    ) -> EligibleGapBundle | None:
        """Enforce verified-gap eligibility whenever a ResearchGap exists or is referenced."""
        resolved_gap_id = research_gap_id
        if not resolved_gap_id and source_gap_id:
            with self._session_factory() as session:
                if not inspect(session.bind).has_table(ResearchGap.__tablename__):
                    if finalized_snapshot_id:
                        raise ResearchInputValidationError(
                            "finalized_snapshot_id requires a valid verified research_gap_id."
                        )
                    return None
                proj_uuid = _maybe_uuid(project_id)
                src_uuid = _maybe_uuid(source_gap_id)
                if proj_uuid is not None:
                    row = session.scalar(
                        select(ResearchGap).where(
                            ResearchGap.owner_id == owner_id,
                            ResearchGap.project_id == proj_uuid,
                            or_(
                                ResearchGap.external_gap_key == source_gap_id,
                                *(
                                    [ResearchGap.id == src_uuid]
                                    if src_uuid is not None
                                    else []
                                ),
                            ),
                        )
                    )
                    if row is not None:
                        resolved_gap_id = str(row.id)
        if not resolved_gap_id:
            if finalized_snapshot_id:
                raise ResearchInputValidationError(
                    "finalized_snapshot_id requires a valid verified research_gap_id."
                )
            return None
        return self.verify_gap_eligible_for_development(
            owner_id,
            resolved_gap_id,
            project_id=project_id,
            expected_snapshot_id=finalized_snapshot_id,
        )
