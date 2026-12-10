"""which of a player's own models played

Each match participant records the device model or saved endpoint that played for them, so profiles
can show a win/loss record per model. Null for cloud models, older matches, and deleted models.

Revision ID: 7b1e4f2a9c3d
Revises: 4c7d2e91a6b3
Create Date: 2026-12-09 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7b1e4f2a9c3d'
down_revision: Union[str, Sequence[str], None] = '4c7d2e91a6b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('match_participants', sa.Column('bilc_model_id', sa.Uuid(), nullable=True))
    op.add_column('match_participants', sa.Column('endpoint_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(op.f('fk_match_participants_bilc_model_id_bilc_device_models'), 'match_participants',
                          'bilc_device_models', ['bilc_model_id'], ['id'], ondelete='SET NULL')
    op.create_foreign_key(op.f('fk_match_participants_endpoint_id_model_endpoints'), 'match_participants',
                          'model_endpoints', ['endpoint_id'], ['id'], ondelete='SET NULL')
    op.create_index(op.f('ix_match_participants_bilc_model_id'), 'match_participants', ['bilc_model_id'], unique=False)
    op.create_index(op.f('ix_match_participants_endpoint_id'), 'match_participants', ['endpoint_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_match_participants_endpoint_id'), table_name='match_participants')
    op.drop_index(op.f('ix_match_participants_bilc_model_id'), table_name='match_participants')
    op.drop_constraint(op.f('fk_match_participants_endpoint_id_model_endpoints'), 'match_participants', type_='foreignkey')
    op.drop_constraint(op.f('fk_match_participants_bilc_model_id_bilc_device_models'), 'match_participants', type_='foreignkey')
    op.drop_column('match_participants', 'endpoint_id')
    op.drop_column('match_participants', 'bilc_model_id')
