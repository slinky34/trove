"""Who linked a KOReader file (so other accounts can't repoint or remove it)

Revision ID: 0027_alias_owner
Revises: 0026_koreader_aliases
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0027_alias_owner"
down_revision: str | None = "0026_koreader_aliases"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("koreader_aliases") as b:
        b.add_column(sa.Column("user_id", sa.Integer, nullable=True))
        b.create_foreign_key("fk_koreader_aliases_user_id", "users", ["user_id"], ["id"], ondelete="CASCADE")


def downgrade() -> None:
    with op.batch_alter_table("koreader_aliases") as b:
        b.drop_constraint("fk_koreader_aliases_user_id", type_="foreignkey")
        b.drop_column("user_id")
