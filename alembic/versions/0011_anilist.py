"""AniList id on series (for manga progress sync)

Revision ID: 0011_anilist
Revises: 0010_oidc
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0011_anilist"
down_revision: str | None = "0010_oidc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("series") as b:
        b.add_column(sa.Column("anilist_id", sa.String(32), nullable=True))
        b.create_index("ix_series_anilist_id", ["anilist_id"])


def downgrade() -> None:
    with op.batch_alter_table("series") as b:
        b.drop_index("ix_series_anilist_id")
        b.drop_column("anilist_id")
