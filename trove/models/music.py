"""Music: artists, albums and songs, what people think of them, and playlists.

Songs have tables of their own instead of sharing `items`. A music library holds tens
of thousands of them, and as items they would swamp home, search, statistics and OPDS,
and every app that lists items.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from trove.models.base import Base, TimestampMixin, utcnow


class MusicArtist(Base, TimestampMixin):
    __tablename__ = "music_artists"
    __table_args__ = (UniqueConstraint("library_id", "key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    sort_name: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
    # The name without case, accents or punctuation, so "Beyoncé" and "Beyonce" are one.
    key: Mapped[str] = mapped_column(String(512), nullable=False)
    picture_path: Mapped[str | None] = mapped_column(String(512))
    # Someone chose these details, so a scan leaves them as they are.
    locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    # The names chosen, folded for searching. `key` keeps what the files say, because that
    # is how a scan finds this again.
    words: Mapped[str | None] = mapped_column(String(1536))
    # Where the details came from, like "deezer:109301", and when that was last tried.
    source: Mapped[str | None] = mapped_column(String(128))
    checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class Album(Base, TimestampMixin):
    __tablename__ = "music_albums"
    __table_args__ = (UniqueConstraint("library_id", "key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="CASCADE"), index=True, nullable=False)
    artist_id: Mapped[int] = mapped_column(ForeignKey("music_artists.id", ondelete="CASCADE"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(1024), nullable=False)
    sort_title: Mapped[str] = mapped_column(String(1024), index=True, nullable=False)
    # What makes songs one album: see `trove/music/scan.py`.
    key: Mapped[str] = mapped_column(String(1024), nullable=False)
    year: Mapped[int | None] = mapped_column(Integer, index=True)
    genre: Mapped[str | None] = mapped_column(String(128), index=True)
    cover_path: Mapped[str | None] = mapped_column(String(512))
    # Someone chose these details, so a scan leaves them as they are.
    locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    # The names chosen, folded for searching. `key` keeps what the files say, because that
    # is how a scan finds this again.
    words: Mapped[str | None] = mapped_column(String(1536))
    # Where the details came from, like "deezer:109301", and when that was last tried.
    source: Mapped[str | None] = mapped_column(String(128))
    checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    added_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True, nullable=False)

    artist: Mapped[MusicArtist] = relationship(lazy="joined", innerjoin=True)


class Track(Base, TimestampMixin):
    __tablename__ = "music_tracks"
    __table_args__ = (Index("ix_music_tracks_order", "album_id", "disc", "number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="CASCADE"), index=True, nullable=False)
    album_id: Mapped[int] = mapped_column(ForeignKey("music_albums.id", ondelete="CASCADE"), index=True, nullable=False)
    # The song's own main artist: on a compilation it isn't the album's.
    artist_id: Mapped[int] = mapped_column(ForeignKey("music_artists.id", ondelete="CASCADE"), index=True, nullable=False)
    # As the file says it: "Dua Lipa feat. DaBaby".
    artist_name: Mapped[str] = mapped_column(String(1024), nullable=False)
    title: Mapped[str] = mapped_column(String(1024), nullable=False)
    # The title without "feat. X" or "Remastered 2011", for matching playlists from elsewhere.
    match_key: Mapped[str] = mapped_column(String(1024), index=True, nullable=False)
    disc: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    number: Mapped[int | None] = mapped_column(Integer)
    year: Mapped[int | None] = mapped_column(Integer)
    genre: Mapped[str | None] = mapped_column(String(128), index=True)
    duration: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    path: Mapped[str] = mapped_column(String(2048), unique=True, nullable=False)
    fmt: Mapped[str] = mapped_column(String(16), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    mtime: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    bitrate: Mapped[int | None] = mapped_column(Integer)  # bits a second
    sample_rate: Mapped[int | None] = mapped_column(Integer)
    bit_depth: Mapped[int | None] = mapped_column(Integer)
    # ReplayGain in dB, when the file has it.
    track_gain: Mapped[float | None] = mapped_column(Float)
    album_gain: Mapped[float | None] = mapped_column(Float)
    # The file is gone. The row stays, so favourites and plays survive a drive that was
    # unplugged or a folder that was put back. No index: nearly every row says no, and
    # SQLite would choose it over the useful ones.
    missing: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Someone chose these details, so a scan leaves them as they are.
    locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    added_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True, nullable=False)

    album: Mapped[Album] = relationship(lazy="joined", innerjoin=True)


class TrackLove(Base):
    """A song someone marked as a favourite."""

    __tablename__ = "music_loves"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    track_id: Mapped[int] = mapped_column(ForeignKey("music_tracks.id", ondelete="CASCADE"), primary_key=True)
    loved_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Play(Base):
    """One song someone listened to. Title, artist and album are kept as they were, so the
    yearly recap still works after a song leaves the library."""

    __tablename__ = "music_plays"
    __table_args__ = (
        UniqueConstraint("user_id", "track_id", "played_at"),
        Index("ix_music_plays_user_time", "user_id", "played_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    track_id: Mapped[int | None] = mapped_column(ForeignKey("music_tracks.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(1024), nullable=False)
    artist: Mapped[str] = mapped_column(String(1024), nullable=False)
    album: Mapped[str] = mapped_column(String(1024), nullable=False)
    # When it started, and how much of it was heard.
    played_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # Waiting to go to their Last.fm account.
    to_send: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)


class Playlist(Base, TimestampMixin):
    __tablename__ = "music_playlists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # Everyone on the server can see and play it. Only its owner changes it.
    shared: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Where it was brought over from: plex, spotify, apple or deezer, and its link or id there.
    source: Mapped[str | None] = mapped_column(String(16))
    source_ref: Mapped[str | None] = mapped_column(String(1024))
    # Look there for new songs every day.
    follow: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)

    entries: Mapped[list[PlaylistEntry]] = relationship(
        back_populates="playlist", cascade="all, delete-orphan", order_by="PlaylistEntry.position"
    )


class PlaylistEntry(Base):
    """A song in a playlist. One the library doesn't have waits here, in its place, with no
    `track_id` until its file turns up."""

    __tablename__ = "music_playlist_entries"
    __table_args__ = (Index("ix_music_playlist_entries_order", "playlist_id", "position"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    playlist_id: Mapped[int] = mapped_column(ForeignKey("music_playlists.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    track_id: Mapped[int | None] = mapped_column(ForeignKey("music_tracks.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(1024), nullable=False)
    artist: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    album: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    duration: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # The song where the playlist came from, so checking again doesn't add it twice.
    source_key: Mapped[str | None] = mapped_column(String(512))
    # Removed here by its owner: kept out of sight, so following doesn't bring it back.
    removed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    added_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    playlist: Mapped[Playlist] = relationship(back_populates="entries")
    track: Mapped[Track | None] = relationship()
