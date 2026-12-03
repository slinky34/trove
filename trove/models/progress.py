"""Per-user reading state, plus the provider-side cache."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from trove.models.base import Base, ReadStatus, TimestampMixin


class ReadingProgress(Base, TimestampMixin):
    """Where one user is in one item.

    Position is stored twice on purpose: `percent` is the portable value every
    client and provider understands, while `locator` holds the format-native
    position (EPUB CFI, page number, audio offset) that a reader needs to resume
    exactly. Reconciling two devices uses `percent`; resuming uses `locator`.
    """

    __tablename__ = "reading_progress"
    __table_args__ = (UniqueConstraint("user_id", "item_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[ReadStatus] = mapped_column(
        Enum(ReadStatus, native_enum=False, length=16),
        default=ReadStatus.UNREAD,
        nullable=False,
    )
    percent: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    locator: Mapped[str | None] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(Integer)
    audio_position_seconds: Mapped[float | None] = mapped_column(Float)
    # Which client wrote this last — used to explain conflicts to the user rather
    # than silently picking a winner.
    source: Mapped[str | None] = mapped_column(String(32))  # web | kobo | hardcover
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_read_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # Set after a successful push so we do not re-send unchanged progress and
    # burn the daily Hardcover quota.
    # Personal rating (0.5–5 stars) and review.
    rating: Mapped[float | None] = mapped_column(Float)
    review: Mapped[str | None] = mapped_column(Text)
    synced_percent: Mapped[float | None] = mapped_column(Float)
    synced_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class Bookmark(Base, TimestampMixin):
    __tablename__ = "bookmarks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    locator: Mapped[str] = mapped_column(Text, nullable=False)
    percent: Mapped[float | None] = mapped_column(Float)
    title: Mapped[str | None] = mapped_column(String(512))
    note: Mapped[str | None] = mapped_column(Text)
    highlight_text: Mapped[str | None] = mapped_column(Text)
    color: Mapped[str | None] = mapped_column(String(16))


class MetadataCache(Base):
    """Persistent response cache for external providers.

    Hardcover's free plan allows 5,000 requests/day. A first scan of a large
    library would blow through that in minutes, so every lookup goes through here
    and negative results are cached too — repeatedly asking about a book the
    provider does not have is the most common way to waste the quota.
    """

    __tablename__ = "metadata_cache"
    __table_args__ = (UniqueConstraint("provider", "cache_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    cache_key: Mapped[str] = mapped_column(String(512), nullable=False)
    payload: Mapped[str | None] = mapped_column(Text)  # JSON; NULL = negative result
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )


class KoboSyncState(Base, TimestampMixin):
    """What a given Kobo device has already been told about a given item.

    The device syncs incrementally and expects us to only send changes. Without
    this table every sync would resend the whole library, which is slow and makes
    the device re-download books it already has.
    """

    __tablename__ = "kobo_sync_state"
    __table_args__ = (UniqueConstraint("device_id", "item_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(
        ForeignKey("kobo_devices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    synced_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Tells the device the book is gone without deleting our record of it.
    removed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Collection(Base, TimestampMixin):
    """A user-curated shelf. Maps onto Kobo's collections and Hardcover's lists."""

    __tablename__ = "collections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    uuid: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    # Smart shelves hold rules (JSON) instead of entries and fill themselves.
    rules: Mapped[str | None] = mapped_column(Text)
    icon: Mapped[str | None] = mapped_column(String(32))
    # Shared shelves are visible (read-only) to every user.
    shared: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pinned: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    entries: Mapped[list[CollectionEntry]] = relationship(
        back_populates="collection", cascade="all, delete-orphan"
    )


class CollectionEntry(Base):
    __tablename__ = "collection_entries"
    __table_args__ = (UniqueConstraint("collection_id", "item_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collection_id: Mapped[int] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    collection: Mapped[Collection] = relationship(back_populates="entries")


class ReadingDay(Base):
    """Seconds spent with one item on one day, for reading/listening stats.

    Built from progress saves: the gap between two saves a few minutes apart
    counts as active reading or listening.
    """

    __tablename__ = "reading_days"
    __table_args__ = (UniqueConstraint("user_id", "item_id", "day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    day: Mapped[dt.date] = mapped_column(Date, index=True, nullable=False)
    seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class ListeningSession(Base):
    """One sitting with a book or audiobook (Audiobookshelf-style sessions):
    when, on what device, from where to where."""

    __tablename__ = "listening_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False)
    device: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    start_position: Mapped[float | None] = mapped_column(Float)  # audio seconds, or percent for books
    end_position: Mapped[float | None] = mapped_column(Float)
