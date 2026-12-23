"""The music library: artists, albums, songs, favourites, plays and playlists

Revision ID: 0031_music
Revises: 0030_invites
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0031_music"
down_revision: str | None = "0030_invites"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "music_artists",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("library_id", sa.Integer(), sa.ForeignKey("libraries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(512), nullable=False),
        sa.Column("sort_name", sa.String(512), nullable=False),
        sa.Column("key", sa.String(512), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("library_id", "key", name="uq_music_artists"),
    )
    op.create_index("ix_music_artists_library_id", "music_artists", ["library_id"])
    op.create_index("ix_music_artists_sort_name", "music_artists", ["sort_name"])
    op.create_table(
        "music_albums",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("library_id", sa.Integer(), sa.ForeignKey("libraries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("artist_id", sa.Integer(), sa.ForeignKey("music_artists.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(1024), nullable=False),
        sa.Column("sort_title", sa.String(1024), nullable=False),
        sa.Column("key", sa.String(1024), nullable=False),
        sa.Column("year", sa.Integer()),
        sa.Column("genre", sa.String(128)),
        sa.Column("cover_path", sa.String(512)),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("library_id", "key", name="uq_music_albums"),
    )
    op.create_index("ix_music_albums_added_at", "music_albums", ["added_at"])
    op.create_index("ix_music_albums_artist_id", "music_albums", ["artist_id"])
    op.create_index("ix_music_albums_genre", "music_albums", ["genre"])
    op.create_index("ix_music_albums_library_id", "music_albums", ["library_id"])
    op.create_index("ix_music_albums_sort_title", "music_albums", ["sort_title"])
    op.create_index("ix_music_albums_year", "music_albums", ["year"])
    op.create_table(
        "music_tracks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("library_id", sa.Integer(), sa.ForeignKey("libraries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("album_id", sa.Integer(), sa.ForeignKey("music_albums.id", ondelete="CASCADE"), nullable=False),
        sa.Column("artist_id", sa.Integer(), sa.ForeignKey("music_artists.id", ondelete="CASCADE"), nullable=False),
        sa.Column("artist_name", sa.String(1024), nullable=False),
        sa.Column("title", sa.String(1024), nullable=False),
        sa.Column("match_key", sa.String(1024), nullable=False),
        sa.Column("disc", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer()),
        sa.Column("year", sa.Integer()),
        sa.Column("genre", sa.String(128)),
        sa.Column("duration", sa.Float(), nullable=False),
        sa.Column("path", sa.String(2048), nullable=False),
        sa.Column("fmt", sa.String(16), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("mtime", sa.Float(), nullable=False),
        sa.Column("bitrate", sa.Integer()),
        sa.Column("sample_rate", sa.Integer()),
        sa.Column("bit_depth", sa.Integer()),
        sa.Column("track_gain", sa.Float()),
        sa.Column("album_gain", sa.Float()),
        sa.Column("missing", sa.Boolean(), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("path"),
    )
    op.create_index("ix_music_tracks_added_at", "music_tracks", ["added_at"])
    op.create_index("ix_music_tracks_album_id", "music_tracks", ["album_id"])
    op.create_index("ix_music_tracks_artist_id", "music_tracks", ["artist_id"])
    op.create_index("ix_music_tracks_genre", "music_tracks", ["genre"])
    op.create_index("ix_music_tracks_library_id", "music_tracks", ["library_id"])
    op.create_index("ix_music_tracks_match_key", "music_tracks", ["match_key"])
    op.create_index("ix_music_tracks_missing", "music_tracks", ["missing"])
    op.create_index("ix_music_tracks_order", "music_tracks", ["album_id", "disc", "number"])
    op.create_table(
        "music_loves",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("track_id", sa.Integer(), sa.ForeignKey("music_tracks.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("loved_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "music_plays",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("track_id", sa.Integer(), sa.ForeignKey("music_tracks.id", ondelete="SET NULL")),
        sa.Column("title", sa.String(1024), nullable=False),
        sa.Column("artist", sa.String(1024), nullable=False),
        sa.Column("album", sa.String(1024), nullable=False),
        sa.Column("played_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("to_send", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("user_id", "track_id", "played_at", name="uq_music_plays"),
    )
    op.create_index("ix_music_plays_track_id", "music_plays", ["track_id"])
    op.create_index("ix_music_plays_to_send", "music_plays", ["to_send"])
    op.create_index("ix_music_plays_user_time", "music_plays", ["user_id", "played_at"])
    op.create_table(
        "music_playlists",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("shared", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(16)),
        sa.Column("source_ref", sa.String(1024)),
        sa.Column("follow", sa.Boolean(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_music_playlists_user_id", "music_playlists", ["user_id"])
    op.create_table(
        "music_playlist_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("playlist_id", sa.Integer(), sa.ForeignKey("music_playlists.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), sa.ForeignKey("music_tracks.id", ondelete="SET NULL")),
        sa.Column("title", sa.String(1024), nullable=False),
        sa.Column("artist", sa.String(1024), nullable=False),
        sa.Column("album", sa.String(1024), nullable=False),
        sa.Column("duration", sa.Float(), nullable=False),
        sa.Column("source_key", sa.String(512)),
        sa.Column("removed", sa.Boolean(), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_music_playlist_entries_order", "music_playlist_entries", ["playlist_id", "position"])
    op.create_index("ix_music_playlist_entries_track_id", "music_playlist_entries", ["track_id"])


def downgrade() -> None:
    for table in ("music_playlist_entries", "music_playlists", "music_plays",
                  "music_loves", "music_tracks", "music_albums", "music_artists"):
        op.drop_table(table)
