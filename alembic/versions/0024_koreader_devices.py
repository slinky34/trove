"""KOReader devices (BookOrbit-style device list with plugin version)

Revision ID: 0024_koreader_devices
Revises: 0023_official_order
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0024_koreader_devices"
down_revision: str | None = "0023_official_order"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "koreader_devices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.String(length=128), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("name", sa.String(length=128), nullable=True),
        sa.Column("plugin_version", sa.String(length=32), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_item_id", sa.Integer(), nullable=True),
        sa.Column("retired", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_koreader_devices_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_koreader_devices")),
        sa.UniqueConstraint("user_id", "device_id", name=op.f("uq_koreader_devices_user_id")),
    )
    with op.batch_alter_table("koreader_devices") as b:
        b.create_index(b.f("ix_koreader_devices_user_id"), ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_table("koreader_devices")
