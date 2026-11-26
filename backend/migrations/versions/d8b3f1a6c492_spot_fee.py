"""spot fee

Revision ID: d8b3f1a6c492
Revises: c5a9e2d4f871
Create Date: 2026-11-26 14:00:00

The spot exchange's taker fee in force, projected from `FeeSet` (M7 review): the order checks, the
engine (through the bridge), the bots and the web read the one rate the chain charges.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d8b3f1a6c492"
down_revision: str | Sequence[str] | None = "c5a9e2d4f871"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "spot_fee",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("fee_bps", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("spot_fee")
