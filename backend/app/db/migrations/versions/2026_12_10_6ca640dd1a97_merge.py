"""merge

Revision ID: 6ca640dd1a97
Revises: 2c83f13ede10, 7b1e4f2a9c3d
Create Date: 2026-12-10 11:20:47.918016

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6ca640dd1a97'
down_revision: Union[str, Sequence[str], None] = ('2c83f13ede10', '7b1e4f2a9c3d')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
