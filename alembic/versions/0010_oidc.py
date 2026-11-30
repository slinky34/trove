"""Single sign-on: link users to an OpenID Connect subject

Revision ID: 0010_oidc
Revises: 0009_access_stats
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010_oidc"
down_revision: str | None = "0009_access_stats"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("oidc_subject", sa.String(255), nullable=True))
        b.create_index("ix_users_oidc_subject", ["oidc_subject"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.drop_index("ix_users_oidc_subject")
        b.drop_column("oidc_subject")
