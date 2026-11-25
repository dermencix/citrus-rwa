"""m11_2 service fees

Revision ID: b7d41e9c2a58
Revises: 8e2f4c6a1b37
Create Date: 2026-11-25 12:00:00

Fixed-fee and hybrid producer agreements (M11, ADR-0013): a tree-season's fee, its payer and the
block it was paid in; the beneficiary share forfeited on approval when the fee was not paid.
Projection columns: a rebuild fills them from the events.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d41e9c2a58"
down_revision: str | Sequence[str] | None = "8e2f4c6a1b37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "tree_seasons",
        sa.Column("fee_wei", sa.Numeric(precision=78, scale=0), server_default="0", nullable=False),
    )
    op.add_column("tree_seasons", sa.Column("fee_payer", sa.String(length=42), nullable=True))
    op.add_column("tree_seasons", sa.Column("fee_paid_block", sa.BigInteger(), nullable=True))
    op.add_column(
        "tree_seasons", sa.Column("forfeited_grams", sa.Numeric(precision=78, scale=0), nullable=True)
    )
    op.add_column(
        "harvest_reports", sa.Column("forfeited_grams", sa.Numeric(precision=78, scale=0), nullable=True)
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("harvest_reports", "forfeited_grams")
    op.drop_column("tree_seasons", "forfeited_grams")
    op.drop_column("tree_seasons", "fee_paid_block")
    op.drop_column("tree_seasons", "fee_payer")
    op.drop_column("tree_seasons", "fee_wei")
