"""m7_6_3 exchange timestamps

Revision ID: 3c1d9a7e5b20
Revises: f79f11cb5ec2
Create Date: 2026-11-22 18:00:00

The engine log gets the database's clock at insert (the engine itself never reads one); existing
rows stay empty rather than get a made-up time. The operator's fills get the times of its stages.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3c1d9a7e5b20"
down_revision: str | Sequence[str] | None = "f79f11cb5ec2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("engine_log", sa.Column("logged_at", sa.DateTime(timezone=True), nullable=True))
    op.alter_column("engine_log", "logged_at", server_default=sa.text("now()"))
    op.add_column("spot_fills", sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("spot_fills", sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("spot_fills", sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("spot_fills", sa.Column("settled_block", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("spot_fills", "settled_block")
    op.drop_column("spot_fills", "settled_at")
    op.drop_column("spot_fills", "sent_at")
    op.drop_column("spot_fills", "seen_at")
    op.drop_column("engine_log", "logged_at")
