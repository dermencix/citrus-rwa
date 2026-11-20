"""feed admin override on latest and hal reference

Revision ID: 65361248a187
Revises: 1ef26e959ffe
Create Date: 2026-11-20 14:21:52.371699

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "65361248a187"
down_revision: str | Sequence[str] | None = "1ef26e959ffe"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("hal_products", sa.Column("ref_admin_override", sa.Boolean(), nullable=True))
    op.add_column("price_feed_latest", sa.Column("admin_override", sa.Boolean(), nullable=True))
    # Existing projections: the same values the handlers now write (a rebuild gives the same result).
    op.execute(
        """
        UPDATE price_feed_latest l SET admin_override = COALESCE((
            SELECT r.admin_override FROM price_feed_reports r
            WHERE r.crop_id = l.crop_id AND r.grade = l.grade AND r.day = l.day
              AND r.source_hash = l.source_hash
            ORDER BY r.block_number DESC, r.log_index DESC LIMIT 1), false)
        """
    )
    op.execute(
        """
        UPDATE hal_products p SET ref_admin_override = l.admin_override
        FROM price_feed_latest l
        WHERE p.ref_source_hash IS NOT NULL AND l.crop_id = p.crop_id AND l.grade = p.grade
          AND l.day = p.ref_source_day AND l.source_hash = p.ref_source_hash
        """
    )
    op.alter_column("price_feed_latest", "admin_override", nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("price_feed_latest", "admin_override")
    op.drop_column("hal_products", "ref_admin_override")
