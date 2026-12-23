"""Remember who signed up with each link

Revision ID: 0033_invite_used
Revises: 0032_music_details
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0033_invite_used"
down_revision: str | None = "0032_music_details"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("invites", sa.Column("used_by", sa.String(64)))
    op.add_column("invites", sa.Column("used_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    # Older servers delete used links, and would take one that's left for a working one.
    op.execute("DELETE FROM invites WHERE used_at IS NOT NULL")
    op.drop_column("invites", "used_at")
    op.drop_column("invites", "used_by")
