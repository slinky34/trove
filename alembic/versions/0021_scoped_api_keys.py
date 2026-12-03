"""Scoped API keys (read-only, some libraries) and custom fields on items

Revision ID: 0021_scoped_api_keys
Revises: 0020_fix_sort_titles
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0021_scoped_api_keys"
down_revision: str | None = "0020_fix_sort_titles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("api_keys") as b:
        b.add_column(sa.Column("read_only", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("library_ids", sa.Text(), nullable=True))
    with op.batch_alter_table("items") as b:
        b.add_column(sa.Column("custom_fields", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("items") as b:
        b.drop_column("custom_fields")
    with op.batch_alter_table("api_keys") as b:
        b.drop_column("library_ids")
        b.drop_column("read_only")
