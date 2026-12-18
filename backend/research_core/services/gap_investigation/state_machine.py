"""Explicit state-transition validation and allowed-action resolution for research gaps."""

from __future__ import annotations

from typing import Literal

from research_core.exceptions import ResearchInputValidationError

GapLifecycleState = Literal[
    "identified",
    "selected",
    "under_investigation",
    "verification_in_progress",
    "verification_completed",
    "refinement_pending",
    "finalized",
    "deferred",
    "rejected",
    "discarded",
]

GAP_LIFECYCLE_STATES: tuple[str, ...] = (
    "identified",
    "selected",
    "under_investigation",
    "verification_in_progress",
    "verification_completed",
    "refinement_pending",
    "finalized",
    "deferred",
    "rejected",
    "discarded",
)

# Explicit directional transition graph preserving researcher authority.
# Notice:
# - Rejected / discarded gaps can NEVER jump directly to finalized or development.
# - Finalized gaps cannot be silently edited; future edits enter refinement_pending
#   or under_investigation via an explicit new version.
ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "identified": (
        "selected",
        "under_investigation",
        "verification_in_progress",
        "deferred",
        "rejected",
        "discarded",
    ),
    "selected": (
        "under_investigation",
        "verification_in_progress",
        "refinement_pending",
        "deferred",
        "rejected",
        "discarded",
    ),
    "under_investigation": (
        "verification_in_progress",
        "refinement_pending",
        "finalized",
        "deferred",
        "rejected",
        "discarded",
    ),
    "verification_in_progress": (
        "verification_completed",
        "under_investigation",
        "refinement_pending",
        "deferred",
    ),
    "verification_completed": (
        "under_investigation",
        "verification_in_progress",
        "refinement_pending",
        "finalized",
        "deferred",
        "rejected",
        "discarded",
    ),
    "refinement_pending": (
        "under_investigation",
        "verification_in_progress",
        "verification_completed",
        "finalized",
        "deferred",
        "rejected",
        "discarded",
    ),
    "finalized": (
        "refinement_pending",
        "under_investigation",
        "deferred",
    ),
    "deferred": (
        "selected",
        "under_investigation",
        "rejected",
        "discarded",
    ),
    "rejected": (
        "under_investigation",
        "discarded",
    ),
    "discarded": (
        "identified",
        "selected",
        "under_investigation",
        "verification_completed",
        "deferred",
    ),
}

INACTIVE_ARCHIVE_STATES: frozenset[str] = frozenset({"deferred", "rejected", "discarded"})


def validate_state_transition(current_state: str, target_state: str) -> str:
    """Validate that a gap transition is allowed by the lifecycle state machine."""
    if current_state not in ALLOWED_TRANSITIONS:
        raise ResearchInputValidationError(f"Unknown current gap state: '{current_state}'.")
    if target_state not in ALLOWED_TRANSITIONS:
        raise ResearchInputValidationError(f"Unknown target gap state: '{target_state}'.")
    if current_state == target_state:
        return target_state
    allowed = ALLOWED_TRANSITIONS[current_state]
    if target_state not in allowed:
        raise ResearchInputValidationError(
            f"Invalid research gap state transition from '{current_state}' to '{target_state}'. "
            f"Allowed targets: {', '.join(allowed)}."
        )
    return target_state


def allowed_actions_for_state(status: str, *, is_discarded: bool = False) -> list[str]:
    """Return UI/API-allowed researcher actions for the current gap state."""
    if is_discarded or status == "discarded":
        return ["view_details", "restore"]

    if status == "rejected":
        return ["view_details", "reopen", "discard"]

    if status == "deferred":
        return ["work_on_gap", "view_details", "reopen", "reject", "discard"]

    if status == "finalized":
        return [
            "work_on_gap",
            "view_details",
            "proceed_to_development",
            "verify",
            "edit",
            "split",
            "create_related",
            "defer",
        ]

    if status == "verification_in_progress":
        return ["work_on_gap", "view_details", "defer"]

    # identified, selected, under_investigation, verification_completed, refinement_pending
    actions = [
        "work_on_gap",
        "view_details",
        "verify",
        "edit",
        "split",
        "create_related",
        "defer",
        "reject",
        "discard",
    ]
    if status in {"under_investigation", "verification_completed", "refinement_pending"}:
        actions.append("finalize")
    return actions


def assert_development_eligible(gap: dict) -> None:
    """Only finalized, non-discarded gaps with an immutable snapshot may enter development."""
    if gap.get("is_discarded") or gap.get("status") == "discarded":
        raise ResearchInputValidationError(
            "Discarded research gaps cannot enter the research development workflow."
        )
    if gap.get("status") == "rejected":
        raise ResearchInputValidationError(
            "Rejected research gaps cannot enter the research development workflow."
        )
    if gap.get("status") != "finalized" or not gap.get("finalized_snapshot_id"):
        raise ResearchInputValidationError(
            "Only finalized research gaps with an approved immutable snapshot can enter hypothesis and model development."
        )
