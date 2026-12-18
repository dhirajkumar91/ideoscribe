"""merge authentication and conversation migration branches

Revision ID: ab72cad46c57
Revises: b8f4e6d0a2c3, c4f91e7a2b30
Create Date: 2026-12-14 06:49:20.458460

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ab72cad46c57'
down_revision: Union[str, Sequence[str], None] = ('b8f4e6d0a2c3', 'c4f91e7a2b30')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
