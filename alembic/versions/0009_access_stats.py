"""Per-user library access and permissions; reading-time stats

Revision ID: 0009_access_stats
Revises: 0008_shelves_ratings
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_access_stats"
down_revision: str | None = "0008_shelves_ratings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("library_ids", sa.Text(), nullable=True))
        b.add_column(sa.Column("permissions", sa.Text(), nullable=True))
    op.create_table(
        "reading_days",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_reading_days_user_id_users"),
            nullable=False,
        ),
        sa.Column(
            "item_id", sa.Integer(),
            sa.ForeignKey("items.id", ondelete="CASCADE", name="fk_reading_days_item_id_items"),
            nullable=False,
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False, server_default="0"),
        sa.UniqueConstraint("user_id", "item_id", "day", name="uq_reading_days_user_id"),
    )
    op.create_index("ix_reading_days_user_id", "reading_days", ["user_id"])
    op.create_index("ix_reading_days_item_id", "reading_days", ["item_id"])
    op.create_index("ix_reading_days_day", "reading_days", ["day"])


def downgrade() -> None:
    op.drop_table("reading_days")
    with op.batch_alter_table("users") as b:
        b.drop_column("permissions")
        b.drop_column("library_ids")
