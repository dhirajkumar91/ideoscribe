"""Join the ai_usage and multi-agent migration branches (no schema change)

Revision ID: b7d1e4c60a25
Revises: a4c8e2f71b90, f4b8c1d29a40
"""

from typing import Sequence, Union


revision: str = "b7d1e4c60a25"
down_revision: Union[str, Sequence[str], None] = ("a4c8e2f71b90", "f4b8c1d29a40")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
