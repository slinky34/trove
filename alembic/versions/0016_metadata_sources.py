"""Per-library metadata source order

Revision ID: 0016_metadata_sources
Revises: 0015_tracking
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0016_metadata_sources"
down_revision: str | None = "0015_tracking"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("libraries") as b:
        b.add_column(sa.Column("metadata_sources", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("libraries") as b:
        b.drop_column("metadata_sources")
