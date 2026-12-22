"""Personal libraries: an owner and a "shared" switch, and Google Drive folders

Revision ID: 0029_personal_libraries
Revises: 0028_koreader_folder_series
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0029_personal_libraries"
down_revision: str | None = "0028_koreader_folder_series"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Plain ADD COLUMN, not a batch rebuild: rebuilding `libraries` on SQLite drops
    # the old table, which would cascade to every item in it.
    if op.get_bind().dialect.name == "sqlite":
        op.execute("ALTER TABLE libraries ADD COLUMN owner_id INTEGER REFERENCES users(id) ON DELETE CASCADE")
    else:
        op.add_column("libraries", sa.Column(
            "owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True))
    op.create_index("ix_libraries_owner_id", "libraries", ["owner_id"])
    op.add_column("libraries", sa.Column("shared", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "drive_folders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("library_id", sa.Integer(), sa.ForeignKey("libraries.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("folder_id", sa.String(256), nullable=False),
        sa.Column("folder_name", sa.String(512), nullable=False),
        sa.Column("watch", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_sync_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "drive_files",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("library_id", sa.Integer(), sa.ForeignKey("libraries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("file_id", sa.String(256), nullable=False),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("path", sa.String(1024), nullable=False),
        sa.UniqueConstraint("library_id", "file_id"),
    )
    op.create_index("ix_drive_files_library_id", "drive_files", ["library_id"])


def downgrade() -> None:
    # Without an owner a personal library would become everyone's, so they go.
    op.execute("DELETE FROM libraries WHERE owner_id IS NOT NULL")
    op.drop_table("drive_files")
    op.drop_table("drive_folders")
    op.drop_index("ix_libraries_owner_id", "libraries")
    op.drop_column("libraries", "shared")
    op.drop_column("libraries", "owner_id")
