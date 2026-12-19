"""Simplify research gap lifecycle to four canonical statuses.

Revision ID: c7e2a9b41d05
Revises: b1c5d8e94f20
Create Date: 2026-12-19 22:50:00.000000
"""

from __future__ import annotations

from typing import Any, Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c7e2a9b41d05"
down_revision: Union[str, Sequence[str], None] = "b1c5d8e94f20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DIRECT_STATUS_MAP: dict[str, str] = {
    "identified": "active",
    "selected": "active",
    "active": "active",
    "under_investigation": "investigating",
    "verification_in_progress": "investigating",
    "refinement_pending": "investigating",
    "investigating": "investigating",
    "verification_completed": "verified",
    "finalized": "verified",
    "verified": "verified",
    "discarded": "discarded",
}

_LEGACY_CHECK = (
    "status IN ('identified', 'selected', 'under_investigation', "
    "'verification_in_progress', 'verification_completed', 'refinement_pending', "
    "'finalized', 'deferred', 'rejected', 'discarded')"
)
_CANONICAL_CHECK = "status IN ('active', 'investigating', 'verified', 'discarded')"


def resolve_migrated_gap_status(
    *,
    status: str | None,
    previous_status: str | None = None,
    is_discarded: bool = False,
    finalized_snapshot_id: Any = None,
    decision_history: Sequence[tuple[str | None, str | None, str | None]] = (),
    has_investigation_session: bool = False,
    version_number: int = 1,
) -> str:
    """Resolve a legacy ResearchGap row into one of the four canonical statuses.

    Preserves audit trails while mapping deferred/rejected records back to their
    most reliable non-deferred/non-rejected canonical lifecycle stage, falling
    back safely to 'active' when prior state cannot be established.
    """
    norm_status = str(status or "").strip().lower()
    if is_discarded or norm_status == "discarded":
        return "discarded"
    if norm_status == "verification_completed" and not finalized_snapshot_id:
        return "investigating"
    if norm_status in _DIRECT_STATUS_MAP:
        return _DIRECT_STATUS_MAP[norm_status]

    if norm_status in {"deferred", "rejected"}:
        candidates: list[str] = []
        if previous_status:
            candidates.append(str(previous_status).strip().lower())
        for decision_type, from_st, to_st in decision_history:
            dt = str(decision_type or "").strip().lower()
            if dt in {"defer", "reject"} and from_st:
                candidates.append(str(from_st).strip().lower())
            if to_st:
                candidates.append(str(to_st).strip().lower())
            if from_st:
                candidates.append(str(from_st).strip().lower())

        for cand in candidates:
            if not cand or cand in {"none", "deferred", "rejected", "discarded"}:
                continue
            if cand == "verification_completed" and not finalized_snapshot_id:
                return "investigating"
            if cand == "verification_completed":
                return "verified"
            mapped = _DIRECT_STATUS_MAP.get(cand)
            if mapped == "verified" and norm_status == "rejected" and not finalized_snapshot_id:
                return "investigating"
            if mapped:
                return mapped

        if finalized_snapshot_id and norm_status != "rejected":
            return "verified"
        if has_investigation_session or (version_number or 1) > 1:
            return "investigating"
        return "active"

    return "active"


_MIGRATE_STATUS_SQL = """
UPDATE research_gaps
SET status = CASE
    WHEN is_discarded = true OR LOWER(status) = 'discarded' THEN 'discarded'
    WHEN LOWER(status) IN ('identified', 'selected', 'active') THEN 'active'
    WHEN LOWER(status) IN ('under_investigation', 'verification_in_progress', 'refinement_pending', 'investigating') THEN 'investigating'
    WHEN LOWER(status) = 'verification_completed' AND finalized_snapshot_id IS NULL THEN 'investigating'
    WHEN LOWER(status) IN ('verification_completed', 'finalized', 'verified') THEN 'verified'
    WHEN LOWER(status) IN ('deferred', 'rejected') THEN
        COALESCE(
            CASE
                WHEN LOWER(previous_status) IN ('identified', 'selected', 'active') THEN 'active'
                WHEN LOWER(previous_status) IN ('under_investigation', 'verification_in_progress', 'refinement_pending', 'investigating') THEN 'investigating'
                WHEN LOWER(previous_status) = 'verification_completed' THEN 'verified'
                WHEN LOWER(previous_status) IN ('finalized', 'verified') AND finalized_snapshot_id IS NOT NULL THEN 'verified'
                WHEN LOWER(previous_status) IN ('finalized', 'verified') AND LOWER(status) = 'rejected' THEN 'investigating'
                WHEN LOWER(previous_status) IN ('finalized', 'verified') THEN 'verified'
                ELSE NULL
            END,
            (
                SELECT CASE
                    WHEN LOWER(gd.from_status) IN ('identified', 'selected', 'active') THEN 'active'
                    WHEN LOWER(gd.from_status) IN ('under_investigation', 'verification_in_progress', 'refinement_pending', 'investigating') THEN 'investigating'
                    WHEN LOWER(gd.from_status) = 'verification_completed' THEN 'verified'
                    WHEN LOWER(gd.from_status) IN ('finalized', 'verified') AND research_gaps.finalized_snapshot_id IS NOT NULL THEN 'verified'
                    WHEN LOWER(gd.from_status) IN ('finalized', 'verified') AND LOWER(research_gaps.status) = 'rejected' THEN 'investigating'
                    WHEN LOWER(gd.from_status) IN ('finalized', 'verified') THEN 'verified'
                    ELSE NULL
                END
                FROM gap_decisions gd
                WHERE gd.research_gap_id = research_gaps.id
                  AND LOWER(gd.decision_type) IN ('defer', 'reject')
                  AND LOWER(gd.from_status) NOT IN ('none', 'deferred', 'rejected', 'discarded', '')
                ORDER BY gd.created_at DESC
                LIMIT 1
            ),
            (
                SELECT CASE
                    WHEN LOWER(gd2.to_status) IN ('identified', 'selected', 'active') THEN 'active'
                    WHEN LOWER(gd2.to_status) IN ('under_investigation', 'verification_in_progress', 'refinement_pending', 'investigating') THEN 'investigating'
                    WHEN LOWER(gd2.to_status) = 'verification_completed' THEN 'verified'
                    WHEN LOWER(gd2.to_status) IN ('finalized', 'verified') AND research_gaps.finalized_snapshot_id IS NOT NULL THEN 'verified'
                    WHEN LOWER(gd2.to_status) IN ('finalized', 'verified') AND LOWER(research_gaps.status) = 'rejected' THEN 'investigating'
                    WHEN LOWER(gd2.to_status) IN ('finalized', 'verified') THEN 'verified'
                    ELSE NULL
                END
                FROM gap_decisions gd2
                WHERE gd2.research_gap_id = research_gaps.id
                  AND LOWER(gd2.to_status) NOT IN ('none', 'deferred', 'rejected', 'discarded', '')
                ORDER BY gd2.created_at DESC
                LIMIT 1
            ),
            CASE
                WHEN EXISTS (
                    SELECT 1 FROM gap_investigation_sessions gis
                    WHERE gis.research_gap_id = research_gaps.id
                ) OR current_version_number > 1 THEN 'investigating'
                ELSE 'active'
            END
        )
    ELSE 'active'
END,
previous_status = CASE
    WHEN previous_status IS NULL THEN NULL
    WHEN LOWER(previous_status) IN ('identified', 'selected', 'active') THEN 'active'
    WHEN LOWER(previous_status) IN ('under_investigation', 'verification_in_progress', 'refinement_pending', 'investigating') THEN 'investigating'
    WHEN LOWER(previous_status) IN ('verification_completed', 'finalized', 'verified') THEN 'verified'
    WHEN LOWER(previous_status) = 'discarded' THEN 'discarded'
    ELSE NULL
END,
is_discarded = CASE
    WHEN is_discarded = true OR LOWER(status) = 'discarded' THEN true
    ELSE false
END
"""


def upgrade() -> None:
    op.drop_constraint("ck_research_gaps_valid_status", "research_gaps", type_="check")
    op.execute(sa.text(_MIGRATE_STATUS_SQL))
    op.alter_column(
        "research_gaps",
        "status",
        existing_type=sa.String(length=40),
        server_default="active",
        existing_nullable=False,
    )
    op.create_check_constraint(
        "ck_research_gaps_valid_status",
        "research_gaps",
        _CANONICAL_CHECK,
    )


def downgrade() -> None:
    op.drop_constraint("ck_research_gaps_valid_status", "research_gaps", type_="check")

    op.execute(
        sa.text(
            "UPDATE research_gaps SET status = CASE "
            "WHEN status = 'active' THEN 'identified' "
            "WHEN status = 'investigating' THEN 'under_investigation' "
            "WHEN status = 'verified' AND finalized_snapshot_id IS NOT NULL THEN 'finalized' "
            "WHEN status = 'verified' THEN 'verification_completed' "
            "ELSE status END"
        )
    )
    op.alter_column(
        "research_gaps",
        "status",
        existing_type=sa.String(length=40),
        server_default="identified",
        existing_nullable=False,
    )
    op.create_check_constraint(
        "ck_research_gaps_valid_status",
        "research_gaps",
        _LEGACY_CHECK,
    )
