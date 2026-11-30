"""Remember which provider record an item was matched to

Revision ID: 0005_metadata_source
Revises: 0004_media_hub
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_metadata_source"
down_revision: str | None = "0004_media_hub"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("items") as b:
        b.add_column(sa.Column("metadata_source", sa.String(128), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("items") as b:
        b.drop_column("metadata_source")
