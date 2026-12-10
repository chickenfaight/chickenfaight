"""merge game columns with async challenges

Revision ID: e4a1c9d27b56
Revises: 6ca640dd1a97, c7b0b21595b2
Create Date: 2026-12-10 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4a1c9d27b56'
down_revision: Union[str, Sequence[str], None] = ('6ca640dd1a97', 'c7b0b21595b2')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
