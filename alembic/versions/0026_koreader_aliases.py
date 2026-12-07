"""KOReader hashes of screen-sized comic copies

Revision ID: 0026_koreader_aliases
Revises: 0025_library_bookdrop
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0026_koreader_aliases"
down_revision: str | None = "0025_library_bookdrop"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "koreader_aliases",
        sa.Column("hash", sa.String(32), primary_key=True),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_koreader_aliases_item_id", "koreader_aliases", ["item_id"])


def downgrade() -> None:
    op.drop_index("ix_koreader_aliases_item_id", table_name="koreader_aliases")
    op.drop_table("koreader_aliases")
