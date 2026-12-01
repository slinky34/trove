"""Token version per user (sign out everywhere on password change)

Revision ID: 0012_token_version
Revises: 0011_anilist
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012_token_version"
down_revision: str | None = "0011_anilist"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.drop_column("token_version")
