"""crop market source and note

Revision ID: f5e55fd035fd
Revises: 65361248a187
Create Date: 2026-11-20 16:01:21.622134

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f5e55fd035fd"
down_revision: str | Sequence[str] | None = "65361248a187"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("crops", sa.Column("market_source", sa.Text(), nullable=True))
    op.add_column("crops", sa.Column("market_note", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("crops", "market_note")
    op.drop_column("crops", "market_source")
