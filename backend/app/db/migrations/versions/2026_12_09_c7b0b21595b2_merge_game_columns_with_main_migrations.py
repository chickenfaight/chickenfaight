"""merge game columns with main migrations

Revision ID: c7b0b21595b2
Revises: 033ba232b7a8, 4c7d2e91a6b3
Create Date: 2026-12-09 15:09:43.020065

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7b0b21595b2'
down_revision: Union[str, Sequence[str], None] = ('033ba232b7a8', '4c7d2e91a6b3')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
