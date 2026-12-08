"""device model removal reaches the device

Removing a device model on the website now stops the device offering it (`MODEL_REMOVE`) instead of
hiding it while the device still offers it. `hidden` becomes `remove_pending`: removed on the website,
and the device hasn't been told yet. Models hidden before this were removed by their owners, so they
leave the lists now and their devices are told on their next HELLO.

Revision ID: 861d1dca6ec7
Revises: 91bccd2aae5b
Create Date: 2026-12-07 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '861d1dca6ec7'
down_revision: Union[str, Sequence[str], None] = '91bccd2aae5b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column('bilc_device_models', 'hidden', new_column_name='remove_pending')
    op.execute("UPDATE bilc_device_models SET offered = false WHERE remove_pending")


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column('bilc_device_models', 'remove_pending', new_column_name='hidden')
