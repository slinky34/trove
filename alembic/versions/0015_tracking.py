"""Per-user tracking: library choice per tracker, and books/series kept out

Revision ID: 0015_tracking
Revises: 0014_api_key_sync
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0015_tracking"
down_revision: str | None = "0014_api_key_sync"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("user_integrations") as b:
        b.add_column(sa.Column("library_ids", sa.Text(), nullable=True))
    with op.batch_alter_table("items") as b:
        b.add_column(sa.Column("storygraph_id", sa.String(length=64), nullable=True))
    op.create_table(
        "tracking_exclusions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=True),
        sa.Column("series_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_tracking_exclusions_user_id_users"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_tracking_exclusions_item_id_items"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["series_id"], ["series.id"], name=op.f("fk_tracking_exclusions_series_id_series"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tracking_exclusions")),
        sa.UniqueConstraint("user_id", "item_id", "series_id", name=op.f("uq_tracking_exclusions_user_id")),
    )
    with op.batch_alter_table("tracking_exclusions") as b:
        b.create_index(b.f("ix_tracking_exclusions_user_id"), ["user_id"], unique=False)
        b.create_index(b.f("ix_tracking_exclusions_item_id"), ["item_id"], unique=False)
        b.create_index(b.f("ix_tracking_exclusions_series_id"), ["series_id"], unique=False)


def downgrade() -> None:
    op.drop_table("tracking_exclusions")
    with op.batch_alter_table("items") as b:
        b.drop_column("storygraph_id")
    with op.batch_alter_table("user_integrations") as b:
        b.drop_column("library_ids")
