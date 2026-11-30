"""Smart/shared shelves; ratings and reviews

Revision ID: 0008_shelves_ratings
Revises: 0007_chapter_overrides
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008_shelves_ratings"
down_revision: str | None = "0007_chapter_overrides"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("collections") as b:
        b.add_column(sa.Column("rules", sa.Text(), nullable=True))
        b.add_column(sa.Column("icon", sa.String(32), nullable=True))
        b.add_column(sa.Column("shared", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("pinned", sa.Boolean(), nullable=False, server_default=sa.true()))
    with op.batch_alter_table("reading_progress") as b:
        b.add_column(sa.Column("rating", sa.Float(), nullable=True))
        b.add_column(sa.Column("review", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("reading_progress") as b:
        b.drop_column("review")
        b.drop_column("rating")
    with op.batch_alter_table("collections") as b:
        for col in ("pinned", "shared", "icon", "rules"):
            b.drop_column(col)
