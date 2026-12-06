"""Per-library Bookdrop folder

Revision ID: 0025_library_bookdrop
Revises: 0024_koreader_devices
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0025_library_bookdrop"
down_revision: str | None = "0024_koreader_devices"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("libraries") as b:
        b.add_column(sa.Column("bookdrop_path", sa.String(1024), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("libraries") as b:
        b.drop_column("bookdrop_path")
