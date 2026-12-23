"""Music details that were looked up or fixed by hand, and pictures of artists

Revision ID: 0032_music_details
Revises: 0031_music
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0032_music_details"
down_revision: str | None = "0031_music"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LOCKED = ("music_artists", "music_albums", "music_tracks")
LOOKED_UP = ("music_artists", "music_albums")


def upgrade() -> None:
    for table in LOCKED:
        op.add_column(table, sa.Column("locked", sa.Boolean(), nullable=False, server_default=sa.false()))
    for table in LOOKED_UP:
        op.add_column(table, sa.Column("words", sa.String(1536)))
        op.add_column(table, sa.Column("source", sa.String(128)))
        op.add_column(table, sa.Column("checked_at", sa.DateTime(timezone=True)))
    op.add_column("music_artists", sa.Column("picture_path", sa.String(512)))


def downgrade() -> None:
    op.drop_column("music_artists", "picture_path")
    for table in LOOKED_UP:
        for column in ("checked_at", "source", "words"):
            op.drop_column(table, column)
    for table in LOCKED:
        op.drop_column(table, "locked")
