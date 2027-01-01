"""Libraries an admin leaves off the home screen

Revision ID: 0034_home_libraries
Revises: 0033_invite_used
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0034_home_libraries"
down_revision: str | None = "0033_invite_used"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("libraries", sa.Column("show_on_home", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("libraries", "show_on_home")
