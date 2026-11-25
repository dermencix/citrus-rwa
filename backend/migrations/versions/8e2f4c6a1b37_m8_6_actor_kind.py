"""m8_6 actor kind

Revision ID: 8e2f4c6a1b37
Revises: 3c1d9a7e5b20
Create Date: 2026-11-24 10:00:00

The terminal (M8.6) labels simulation bots: an actor is the market maker, another bot, or neither
(a person or a role; NULL).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8e2f4c6a1b37"
down_revision: str | Sequence[str] | None = "3c1d9a7e5b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("actors", sa.Column("kind", sa.String(length=20), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("actors", "kind")
