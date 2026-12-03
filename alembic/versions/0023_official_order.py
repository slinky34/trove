"""Official chapter order from a publisher's site (WEBTOON, Tapas, ...)

Revision ID: 0023_official_order
Revises: 0022_library_icon
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0023_official_order"
down_revision: str | None = "0022_library_icon"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("series") as b:
        b.add_column(sa.Column("official_url", sa.String(length=1024), nullable=True))
    with op.batch_alter_table("items") as b:
        b.add_column(sa.Column("official_order", sa.Float(), nullable=True))
        b.add_column(sa.Column("official_title", sa.String(length=512), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("items") as b:
        b.drop_column("official_title")
        b.drop_column("official_order")
    with op.batch_alter_table("series") as b:
        b.drop_column("official_url")
