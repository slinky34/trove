"""Library-only follows: download mode and series link

Revision ID: 0006_follow_modes
Revises: 0005_metadata_source
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_follow_modes"
down_revision: str | None = "0005_metadata_source"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("source_follows") as b:
        b.add_column(sa.Column("download_mode", sa.String(8), nullable=False, server_default="all"))
        b.add_column(sa.Column("series_id", sa.Integer(), nullable=True))
        b.add_column(sa.Column("known_chapters", sa.Text(), nullable=True))
        b.create_foreign_key(
            "fk_source_follows_series_id_series", "series", ["series_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    with op.batch_alter_table("source_follows") as b:
        b.drop_constraint("fk_source_follows_series_id_series", type_="foreignkey")
        b.drop_column("known_chapters")
        b.drop_column("series_id")
        b.drop_column("download_mode")
