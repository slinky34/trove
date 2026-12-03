"""Series relationships (sequel, prequel, spin-off, adaptation...)

Revision ID: 0019_series_links
Revises: 0018_listening_sessions
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0019_series_links"
down_revision: str | None = "0018_listening_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "series_links",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=True),
        sa.Column("relation", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=True),
        sa.Column("anilist_id", sa.String(length=32), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["series.id"], name=op.f("fk_series_links_series_id_series"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_id"], ["series.id"], name=op.f("fk_series_links_target_id_series"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_series_links")),
    )
    with op.batch_alter_table("series_links") as b:
        b.create_index(b.f("ix_series_links_series_id"), ["series_id"], unique=False)
    with op.batch_alter_table("series") as b:
        b.add_column(sa.Column("links_looked_up_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("series") as b:
        b.drop_column("links_looked_up_at")
    op.drop_table("series_links")
