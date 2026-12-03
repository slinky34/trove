"""API keys double as KOReader sync logins

Revision ID: 0014_api_key_sync
Revises: 0013_api_keys
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0014_api_key_sync"
down_revision: str | None = "0013_api_keys"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("api_keys") as b:
        b.add_column(sa.Column("sync_digest", sa.String(length=64), nullable=True))
        b.create_index(b.f("ix_api_keys_sync_digest"), ["sync_digest"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("api_keys") as b:
        b.drop_index(b.f("ix_api_keys_sync_digest"))
        b.drop_column("sync_digest")
