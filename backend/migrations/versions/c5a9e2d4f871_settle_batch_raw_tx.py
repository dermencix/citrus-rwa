"""settle batch raw tx

Revision ID: c5a9e2d4f871
Revises: b7d41e9c2a58
Create Date: 2026-11-26 10:00:00

The operator signs a batch's transaction and records it, with its hash, before sending it: an
answer lost on the way back is recovered by that hash (and the same bytes sent again), never by
putting the fills back.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c5a9e2d4f871"
down_revision: str | Sequence[str] | None = "b7d41e9c2a58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("spot_settle_batches", sa.Column("raw_tx", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("spot_settle_batches", "raw_tx")
