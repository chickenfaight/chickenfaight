"""chickens and device models

Saved endpoints and the models a device offers each get a chicken (color, shape, hat), and a device
can offer several local models (`HELLO.models`), each with its own row, name, chicken, and a flag for
models their owner removed.

Revision ID: 91bccd2aae5b
Revises: f26022d6fdbe
Create Date: 2026-12-07 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '91bccd2aae5b'
down_revision: Union[str, Sequence[str], None] = 'f26022d6fdbe'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CHICKEN_TABLES = ('model_endpoints',)


def chicken_columns() -> list[sa.Column]:
    return [
        sa.Column('chicken_color', sa.String(length=16), server_default='sunny', nullable=False),
        sa.Column('chicken_shape', sa.String(length=16), server_default='round', nullable=False),
        sa.Column('chicken_hat', sa.String(length=16), server_default='none', nullable=False),
    ]


def upgrade() -> None:
    """Upgrade schema."""
    for table in CHICKEN_TABLES:
        for column in chicken_columns():
            op.add_column(table, column)
    op.create_table('bilc_device_models',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('device_id', sa.Uuid(), nullable=False),
    sa.Column('local_name', sa.String(length=128), nullable=False),
    sa.Column('display_name', sa.String(length=64), nullable=True),
    sa.Column('model_metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('offered', sa.Boolean(), server_default='true', nullable=False),
    sa.Column('hidden', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    *chicken_columns(),
    sa.ForeignKeyConstraint(['device_id'], ['bilc_devices.id'], name=op.f('fk_bilc_device_models_device_id_bilc_devices'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_bilc_device_models')),
    sa.UniqueConstraint('device_id', 'local_name', name=op.f('uq_bilc_device_models_device_id'))
    )
    op.create_index(op.f('ix_bilc_device_models_device_id'), 'bilc_device_models', ['device_id'], unique=False)
    # Each device's one model so far becomes its first model row.
    op.execute(
        "INSERT INTO bilc_device_models (id, device_id, local_name, model_metadata, offered) "
        "SELECT gen_random_uuid(), id, left(model_metadata->>'name', 128), model_metadata, true "
        "FROM bilc_devices WHERE revoked_at IS NULL AND model_metadata->>'name' IS NOT NULL"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_bilc_device_models_device_id'), table_name='bilc_device_models')
    op.drop_table('bilc_device_models')
    for table in reversed(CHICKEN_TABLES):
        for column in ('chicken_hat', 'chicken_shape', 'chicken_color'):
            op.drop_column(table, column)
