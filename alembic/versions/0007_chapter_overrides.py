"""Manual chapter type and volume number for comics

Revision ID: 0007_chapter_overrides
Revises: 0006_follow_modes
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007_chapter_overrides"
down_revision: str | None = "0006_follow_modes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("items") as b:
        b.add_column(sa.Column("chapter_kind", sa.String(8), nullable=True))
        b.add_column(sa.Column("volume_number", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("items") as b:
        b.drop_column("volume_number")
        b.drop_column("chapter_kind")
