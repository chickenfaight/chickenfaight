"""custom lobbies

A match played from a custom lobby is unranked and marked `custom`. A topic the host typed is saved
as a never-active topic marked `is_custom`, so history can show it but ranked play, the topic picker,
and the admin list never do.

Revision ID: 4c7d2e91a6b3
Revises: 861d1dca6ec7
Create Date: 2026-12-09 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4c7d2e91a6b3'
down_revision: Union[str, Sequence[str], None] = '861d1dca6ec7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('matches', sa.Column('custom', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('topics', sa.Column('is_custom', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column('topics', 'is_custom')
    op.drop_column('matches', 'custom')
