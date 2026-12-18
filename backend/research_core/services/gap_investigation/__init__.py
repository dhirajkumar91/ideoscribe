"""Interactive research gap lifecycle, verification modes, and investigation orchestration."""

from research_core.services.gap_investigation.state_machine import (
    ALLOWED_TRANSITIONS,
    GAP_LIFECYCLE_STATES,
    INACTIVE_ARCHIVE_STATES,
    allowed_actions_for_state,
    assert_development_eligible,
    validate_state_transition,
)

__all__ = [
    "ALLOWED_TRANSITIONS",
    "GAP_LIFECYCLE_STATES",
    "INACTIVE_ARCHIVE_STATES",
    "allowed_actions_for_state",
    "assert_development_eligible",
    "validate_state_transition",
]
