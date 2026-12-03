"""Listening and reading sessions

Revision ID: 0018_listening_sessions
Revises: 0017_people_lookup
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0018_listening_sessions"
down_revision: str | None = "0017_people_lookup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "listening_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("device", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("start_position", sa.Float(), nullable=True),
        sa.Column("end_position", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_listening_sessions_user_id_users"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_listening_sessions_item_id_items"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_listening_sessions")),
    )
    with op.batch_alter_table("listening_sessions") as b:
        b.create_index(b.f("ix_listening_sessions_user_id"), ["user_id"], unique=False)
        b.create_index(b.f("ix_listening_sessions_item_id"), ["item_id"], unique=False)
        b.create_index(b.f("ix_listening_sessions_ended_at"), ["ended_at"], unique=False)


def downgrade() -> None:
    op.drop_table("listening_sessions")
