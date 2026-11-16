"""metadata documents: immutable NFT metadata versions

Revision ID: a3c5e7f9b1d2
Revises: d2390b495fb0
Create Date: 2026-11-16 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a3c5e7f9b1d2"
down_revision: str | Sequence[str] | None = "d2390b495fb0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "metadata_documents",
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("token_id", sa.Numeric(precision=78, scale=0), autoincrement=False, nullable=False),
        sa.Column("version", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("kind", "token_id", "version", name=op.f("pk_metadata_documents")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("metadata_documents")
