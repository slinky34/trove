"""When each person's photo and bio were last looked up

Revision ID: 0017_people_lookup
Revises: 0016_metadata_sources
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0017_people_lookup"
down_revision: str | None = "0016_metadata_sources"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("authors") as b:
        b.add_column(sa.Column("looked_up_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("authors") as b:
        b.drop_column("looked_up_at")
