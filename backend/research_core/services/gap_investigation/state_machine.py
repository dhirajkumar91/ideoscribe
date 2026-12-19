"""Explicit state-transition validation and allowed-action resolution for research gaps."""

from __future__ import annotations

from typing import Literal

from research_core.exceptions import ResearchInputValidationError

GapLifecycleState = Literal[
    "active",
    "investigating",
    "verified",
    "discarded",
]

GAP_LIFECYCLE_STATES: tuple[str, ...] = (
    "active",
    "investigating",
    "verified",
    "discarded",
)

# Explicit directional transition graph preserving researcher authority.
# Notice:
# - Discarded gaps can NEVER jump directly to verified or enter development;
#   they must be restored to active first.
# - Verified gaps with approved snapshots cannot be silently edited; edits or
#   explicit reopen actions move the gap back to investigating.
ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "active": (
        "investigating",
        "discarded",
    ),
    "investigating": (
        "active",
        "verified",
        "discarded",
    ),
    "verified": (
        "investigating",
        "discarded",
    ),
    "discarded": (
        "active",
    ),
}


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


def allowed_actions_for_state(
    status: str,
    *,
    is_discarded: bool = False,
    development_eligible: bool | None = None,
) -> list[str]:
    """Return UI/API-allowed researcher actions for the current canonical gap state."""
    if is_discarded or status == "discarded":
        return ["view_details", "restore"]

    if status == "verified":
        can_develop = True if development_eligible is None else bool(development_eligible)
        actions = [
            "work_on_gap",
            "view_details",
        ]
        if can_develop:
            actions.append("proceed_to_development")
        else:
            actions.extend(["complete_snapshot_approval", "finalize"])
        actions.extend([
            "reopen",
            "edit",
            "split",
            "create_related",
            "discard",
        ])
        return actions

    if status == "investigating":
        return [
            "work_on_gap",
            "view_details",
            "verify",
            "edit",
            "split",
            "create_related",
            "discard",
            "finalize",
        ]

    # active
    return [
        "work_on_gap",
        "view_details",
        "verify",
        "edit",
        "split",
        "create_related",
        "discard",
    ]


def assert_development_eligible(gap: dict) -> None:
    """Only verified, non-discarded gaps with an immutable snapshot may enter development."""
    if gap.get("is_discarded") or gap.get("status") == "discarded":
        raise ResearchInputValidationError(
            "Discarded research gaps cannot enter the research development workflow."
        )
    if gap.get("status") != "verified" or not gap.get("finalized_snapshot_id") or gap.get("development_eligible") is False:
        reason = gap.get("development_eligibility_reason")
        raise ResearchInputValidationError(
            reason
            or "Only verified research gaps with an approved immutable snapshot can enter hypothesis and model development."
        )
