"""Podcast subscriptions and media requests."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from trove.models.base import Base, TimestampMixin


class PodcastFeed(Base, TimestampMixin):
    """An RSS feed subscribed into a podcast library.

    The podcast itself is a Series; each episode is an Item in that series.
    Episodes are listed as soon as the feed is read and stream from the
    publisher until downloaded into the library folder.
    """

    __tablename__ = "podcast_feeds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    library_id: Mapped[int] = mapped_column(
        ForeignKey("libraries.id", ondelete="CASCADE"), index=True, nullable=False
    )
    series_id: Mapped[int | None] = mapped_column(
        ForeignKey("series.id", ondelete="SET NULL"), index=True
    )
    feed_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    author: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(String(2048))
    # Download new episodes into the library folder as they appear.
    auto_download: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Keep only this many downloaded episodes (0 = keep all).
    keep_latest: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class MediaRequest(Base, TimestampMixin):
    """Someone asking for a book, audiobook, album/song or manga series.

    `kind` decides which service fulfils it: Shelfmark for books/audiobooks,
    Lidarr or deemix for music, Suwayomi for manga/manhwa/comics.
    """

    __tablename__ = "media_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # book | audiobook | music | manga
    kind: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(1024), nullable=False)
    creator: Mapped[str | None] = mapped_column(String(512))  # author / artist
    cover_url: Mapped[str | None] = mapped_column(String(2048))
    year: Mapped[str | None] = mapped_column(String(8))
    # The service-specific search hit, as JSON, so fulfilment can act on exactly
    # what the person picked rather than re-searching by title.
    payload: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(String(64))  # where the hit came from
    # pending | approved | processing | available | failed | declined
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, nullable=False)
    service: Mapped[str | None] = mapped_column(String(32))  # which service took it
    external_ref: Mapped[str | None] = mapped_column(String(255))
    note: Mapped[str | None] = mapped_column(Text)
    user_note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class KosyncDocument(Base, TimestampMixin):
    """KOReader's own position for a document, exactly as KOReader sent it.

    KOReader's `progress` is an xpointer (or a page number) that only KOReader
    understands, so it is kept here verbatim and handed back on pull. When the
    document hash matches a file in a library, the percentage is also mirrored
    into that item's ReadingProgress so the web UI and dashboards see it.
    """

    __tablename__ = "kosync_documents"
    __table_args__ = (UniqueConstraint("user_id", "document"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    document: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    progress: Mapped[str | None] = mapped_column(Text)
    percentage: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    device: Mapped[str | None] = mapped_column(String(128))
    device_id: Mapped[str | None] = mapped_column(String(128))
    timestamp: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class SourceFollow(Base, TimestampMixin):
    """A series followed on a built-in source (e.g. MangaDex).

    Like a Suwayomi library entry: all chapters are downloaded as CBZ into
    `folder`, and new chapters are fetched as they come out.
    """

    __tablename__ = "source_follows"
    __table_args__ = (UniqueConstraint("source", "source_id", "language"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    library_id: Mapped[int] = mapped_column(
        ForeignKey("libraries.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)  # "mangadex"
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    cover_url: Mapped[str | None] = mapped_column(String(2048))
    folder: Mapped[str] = mapped_column(String(2048), nullable=False)
    auto_update: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # JSON list of chapter ids already saved, so renamed files are not refetched.
    downloaded: Mapped[str | None] = mapped_column(Text)
    total_chapters: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # idle | queued | downloading | error
    state: Mapped[str] = mapped_column(String(16), default="queued", nullable=False)
    last_checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[int | None] = mapped_column(
        ForeignKey("media_requests.id", ondelete="SET NULL")
    )
    # all = download every chapter; new = only chapters released from now on;
    # none = in the library and read from the source, nothing downloaded.
    download_mode: Mapped[str] = mapped_column(String(8), default="all", nullable=False)
    series_id: Mapped[int | None] = mapped_column(ForeignKey("series.id", ondelete="SET NULL"))
    # Chapter ids known at the time of following, for download_mode == "new".
    known_chapters: Mapped[str | None] = mapped_column(Text)


class KoreaderDevice(Base):
    """A KOReader install, seen through progress sync or the Trove plugin."""

    __tablename__ = "koreader_devices"
    __table_args__ = (UniqueConstraint("user_id", "device_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False)
    model: Mapped[str | None] = mapped_column(String(128))
    name: Mapped[str | None] = mapped_column(String(128))
    plugin_version: Mapped[str | None] = mapped_column(String(32))
    last_seen_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_item_id: Mapped[int | None] = mapped_column(Integer)
    retired: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="0")


class KoreaderAlias(Base):
    """Another file KOReader may hold for an item: the screen-sized comic copy
    Trove makes for e-readers (trove/eink.py). Its bytes differ from the library
    file, so its KOReader hash does too; this maps that hash back to the item so
    progress, status and highlights from the copy still land on the chapter."""

    __tablename__ = "koreader_aliases"

    hash: Mapped[str] = mapped_column(String(32), primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False)
    # Who linked it by hand (POST /koreader/link); None for Trove's own copies.
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: dt.datetime.now(dt.UTC), nullable=False
    )
