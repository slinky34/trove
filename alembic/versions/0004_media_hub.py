"""Podcasts, requests, KOReader sync, dashboards, audiobook chapters

Revision ID: 0004_media_hub
Revises: 0003_encrypt_credentials
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_media_hub"
down_revision: str | None = "0003_encrypt_credentials"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    with op.batch_alter_table("items") as b:
        b.add_column(sa.Column("chapters", sa.Text(), nullable=True))
        b.add_column(sa.Column("guid", sa.String(1024), nullable=True))
        b.add_column(sa.Column("enclosure_url", sa.String(2048), nullable=True))
        b.create_index("ix_items_guid", ["guid"])

    with op.batch_alter_table("media_files") as b:
        b.add_column(sa.Column("koreader_hash", sa.String(32), nullable=True))
        b.create_index("ix_media_files_koreader_hash", ["koreader_hash"])

    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("preferences", sa.Text(), nullable=True))
        b.add_column(sa.Column("kosync_username", sa.String(64), nullable=True))
        b.add_column(sa.Column("kosync_key_hash", sa.Text(), nullable=True))
        b.add_column(
            sa.Column(
                "auto_approve_requests", sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )
        b.create_unique_constraint("uq_users_kosync_username", ["kosync_username"])

    op.create_table(
        "podcast_feeds",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "library_id",
            sa.Integer(),
            sa.ForeignKey(
                "libraries.id", ondelete="CASCADE", name="fk_podcast_feeds_library_id_libraries"
            ),
            nullable=False,
        ),
        sa.Column(
            "series_id",
            sa.Integer(),
            sa.ForeignKey(
                "series.id", ondelete="SET NULL", name="fk_podcast_feeds_series_id_series"
            ),
            nullable=True,
        ),
        sa.Column("feed_url", sa.String(2048), nullable=False),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("author", sa.String(255), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("image_url", sa.String(2048), nullable=True),
        sa.Column("auto_download", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("keep_latest", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        *_ts(),
    )
    op.create_index("ix_podcast_feeds_library_id", "podcast_feeds", ["library_id"])
    op.create_index("ix_podcast_feeds_series_id", "podcast_feeds", ["series_id"])

    op.create_table(
        "media_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_media_requests_user_id_users"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("title", sa.String(1024), nullable=False),
        sa.Column("creator", sa.String(512), nullable=True),
        sa.Column("cover_url", sa.String(2048), nullable=True),
        sa.Column("year", sa.String(8), nullable=True),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("source", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("service", sa.String(32), nullable=True),
        sa.Column("external_ref", sa.String(255), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("user_note", sa.Text(), nullable=True),
        sa.Column(
            "decided_by",
            sa.Integer(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL", name="fk_media_requests_decided_by_users"
            ),
            nullable=True,
        ),
        *_ts(),
    )
    op.create_index("ix_media_requests_user_id", "media_requests", ["user_id"])
    op.create_index("ix_media_requests_kind", "media_requests", ["kind"])
    op.create_index("ix_media_requests_status", "media_requests", ["status"])

    op.create_table(
        "kosync_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_kosync_documents_user_id_users"),
            nullable=False,
        ),
        sa.Column("document", sa.String(64), nullable=False),
        sa.Column("progress", sa.Text(), nullable=True),
        sa.Column("percentage", sa.Float(), nullable=False, server_default="0"),
        sa.Column("device", sa.String(128), nullable=True),
        sa.Column("device_id", sa.String(128), nullable=True),
        sa.Column("timestamp", sa.Integer(), nullable=False, server_default="0"),
        *_ts(),
        sa.UniqueConstraint("user_id", "document", name="uq_kosync_documents_user_id"),
    )
    op.create_index("ix_kosync_documents_user_id", "kosync_documents", ["user_id"])
    op.create_index("ix_kosync_documents_document", "kosync_documents", ["document"])

    op.create_table(
        "source_follows",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "library_id",
            sa.Integer(),
            sa.ForeignKey(
                "libraries.id", ondelete="CASCADE", name="fk_source_follows_library_id_libraries"
            ),
            nullable=False,
        ),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("source_id", sa.String(64), nullable=False),
        sa.Column("language", sa.String(16), nullable=False, server_default="en"),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("cover_url", sa.String(2048), nullable=True),
        sa.Column("folder", sa.String(2048), nullable=False),
        sa.Column("auto_update", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("downloaded", sa.Text(), nullable=True),
        sa.Column("total_chapters", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("state", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "request_id",
            sa.Integer(),
            sa.ForeignKey(
                "media_requests.id",
                ondelete="SET NULL",
                name="fk_source_follows_request_id_media_requests",
            ),
            nullable=True,
        ),
        *_ts(),
        sa.UniqueConstraint("source", "source_id", "language", name="uq_source_follows_source"),
    )
    op.create_index("ix_source_follows_library_id", "source_follows", ["library_id"])


def downgrade() -> None:
    op.drop_table("source_follows")
    op.drop_table("kosync_documents")
    op.drop_table("media_requests")
    op.drop_table("podcast_feeds")
    with op.batch_alter_table("users") as b:
        b.drop_constraint("uq_users_kosync_username", type_="unique")
        for col in ("auto_approve_requests", "kosync_key_hash", "kosync_username", "preferences"):
            b.drop_column(col)
    with op.batch_alter_table("media_files") as b:
        b.drop_index("ix_media_files_koreader_hash")
        b.drop_column("koreader_hash")
    with op.batch_alter_table("items") as b:
        b.drop_index("ix_items_guid")
        for col in ("enclosure_url", "guid", "chapters"):
            b.drop_column(col)
