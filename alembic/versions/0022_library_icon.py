"""An emoji (or short label) per library for the sidebar

Revision ID: 0022_library_icon
Revises: 0021_scoped_api_keys
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0022_library_icon"
down_revision: str | None = "0021_scoped_api_keys"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("libraries") as b:
        b.add_column(sa.Column("icon", sa.String(length=16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("libraries") as b:
        b.drop_column("icon")
