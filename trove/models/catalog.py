"""The catalog: series, items (books/audiobooks/comic issues), files, and people.

One `Item` table backs all three media types rather than three parallel tables.
They share ~90% of their columns and every cross-cutting feature (search, progress,
collections, the Kobo endpoint) would otherwise need three code paths. The handful
of type-specific fields are nullable and documented below.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from trove.models.base import Base, MediaType, TimestampMixin

item_tags = Table(
    "item_tags",
    Base.metadata,
    Column("item_id", ForeignKey("items.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


class Tag(Base):
    """Genres, categories and free tags share one table, split by `kind`."""

    __tablename__ = "tags"
    __table_args__ = (UniqueConstraint("kind", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), default="tag", nullable=False)

    items: Mapped[list[Item]] = relationship(secondary=item_tags, back_populates="tags")


class Author(Base):
    """A person credited on an item: writer, artist, narrator, translator."""

    __tablename__ = "authors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    sort_name: Mapped[str | None] = mapped_column(String(255), index=True)
    biography: Mapped[str | None] = mapped_column(Text)
    image_path: Mapped[str | None] = mapped_column(String(512))
    hardcover_id: Mapped[str | None] = mapped_column(String(32), index=True)
    # Last automatic photo/bio lookup, so people nobody knows aren't asked about daily.
    looked_up_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    credits: Mapped[list[ItemCredit]] = relationship(
        back_populates="author", cascade="all, delete-orphan"
    )


class ItemCredit(Base):
    __tablename__ = "item_credits"
    __table_args__ = (UniqueConstraint("item_id", "author_id", "role"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    author_id: Mapped[int] = mapped_column(
        ForeignKey("authors.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # author | narrator | artist | writer | translator | illustrator
    role: Mapped[str] = mapped_column(String(24), default="author", nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    item: Mapped[Item] = relationship(back_populates="credits")
    author: Mapped[Author] = relationship(back_populates="credits")


class Series(Base, TimestampMixin):
    """A multi-volume work. Essential for manga (one series, 200 chapters) and
    used loosely for book series ("Discworld #5")."""

    __tablename__ = "series"
    __table_args__ = (UniqueConstraint("library_id", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    library_id: Mapped[int] = mapped_column(
        ForeignKey("libraries.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
    sort_name: Mapped[str | None] = mapped_column(String(512), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    cover_path: Mapped[str | None] = mapped_column(String(512))
    # "ongoing" | "completed" | "hiatus" | "cancelled" — from MangaUpdates where known.
    status: Mapped[str | None] = mapped_column(String(24))
    total_volumes: Mapped[int | None] = mapped_column(Integer)
    mangaupdates_id: Mapped[str | None] = mapped_column(String(32), index=True)
    hardcover_id: Mapped[str | None] = mapped_column(String(32), index=True)
    anilist_id: Mapped[str | None] = mapped_column(String(32), index=True)
    folder_path: Mapped[str | None] = mapped_column(String(1024))

    items: Mapped[list[Item]] = relationship(back_populates="series", cascade="all, delete-orphan")
    links_looked_up_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # The series on a publisher's site, for its official chapter order.
    official_url: Mapped[str | None] = mapped_column(String(1024))


class Item(Base, TimestampMixin):
    """One readable/listenable thing: a book, an audiobook, or a comic volume."""

    __tablename__ = "items"
    __table_args__ = (
        Index("ix_items_library_sort", "library_id", "sort_title"),
        Index("ix_items_series_index", "series_id", "series_index"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    library_id: Mapped[int] = mapped_column(
        ForeignKey("libraries.id", ondelete="CASCADE"), index=True, nullable=False
    )
    series_id: Mapped[int | None] = mapped_column(
        ForeignKey("series.id", ondelete="SET NULL"), index=True
    )
    media_type: Mapped[MediaType] = mapped_column(
        Enum(MediaType, native_enum=False, length=16), index=True, nullable=False
    )

    title: Mapped[str] = mapped_column(String(1024), nullable=False)
    sort_title: Mapped[str] = mapped_column(String(1024), index=True, nullable=False)
    subtitle: Mapped[str | None] = mapped_column(String(1024))
    description: Mapped[str | None] = mapped_column(Text)
    series_index: Mapped[float | None] = mapped_column(Float)  # 6.5 exists in manga
    language: Mapped[str | None] = mapped_column(String(16))
    publisher: Mapped[str | None] = mapped_column(String(255))
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    cover_path: Mapped[str | None] = mapped_column(String(512))

    # External identifiers, used to avoid re-querying providers and to sync progress.
    isbn13: Mapped[str | None] = mapped_column(String(20), index=True)
    asin: Mapped[str | None] = mapped_column(String(20), index=True)
    hardcover_id: Mapped[str | None] = mapped_column(String(32), index=True)
    hardcover_edition_id: Mapped[str | None] = mapped_column(String(32))
    mangaupdates_id: Mapped[str | None] = mapped_column(String(32), index=True)
    # The StoryGraph book id once matched (no public API, so it is found by search).
    storygraph_id: Mapped[str | None] = mapped_column(String(64))
    # Kobo identifies books by UUID and refuses to sync anything without a stable one.
    uuid: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)

    # Type-specific: books/comics use page_count, audiobooks use duration_seconds.
    page_count: Mapped[int | None] = mapped_column(Integer)
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    # Audiobooks: JSON list of {"title", "start"} (seconds from the start of the
    # whole book, across all files). Embedded M4B chapters, or one per file.
    chapters: Mapped[str | None] = mapped_column(Text)

    # Podcast episodes: the feed's GUID and the remote enclosure. An episode that
    # has not been downloaded has no MediaFile and streams from enclosure_url.
    guid: Mapped[str | None] = mapped_column(String(1024), index=True)
    enclosure_url: Mapped[str | None] = mapped_column(String(2048))

    metadata_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Comics: set by hand to override what the file name suggests.
    # chapter_kind: volume | chapter | special; series_index holds the number.
    chapter_kind: Mapped[str | None] = mapped_column(String(8))
    volume_number: Mapped[float | None] = mapped_column(Float)
    # "provider:remote_id" of the record last applied, so Refresh can re-pull it.
    # Extra fields, {"Read in": "2019", ...}: Calibre custom columns, or your own.
    custom_fields: Mapped[str | None] = mapped_column(Text)
    # Position and title on the publisher's own chapter list (side stories included).
    official_order: Mapped[float | None] = mapped_column(Float)
    official_title: Mapped[str | None] = mapped_column(String(512))
    metadata_source: Mapped[str | None] = mapped_column(String(128))
    metadata_fetched_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    added_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=dt.datetime.utcnow, nullable=False, index=True
    )

    series: Mapped[Series | None] = relationship(back_populates="items")
    files: Mapped[list[MediaFile]] = relationship(
        back_populates="item", cascade="all, delete-orphan", order_by="MediaFile.sequence"
    )
    credits: Mapped[list[ItemCredit]] = relationship(
        back_populates="item", cascade="all, delete-orphan", order_by="ItemCredit.position"
    )
    tags: Mapped[list[Tag]] = relationship(secondary=item_tags, back_populates="items")

    @property
    def authors(self) -> list[Author]:
        return [c.author for c in self.credits if c.role in ("author", "writer")]

    @property
    def narrators(self) -> list[Author]:
        return [c.author for c in self.credits if c.role == "narrator"]


class MediaFile(Base, TimestampMixin):
    """A file on disk backing an item.

    An item has many files when it is an audiobook split into chapters, or a book
    available in several formats. `sequence` orders audiobook parts; for ebooks it
    is 0 and `fmt` distinguishes them.
    """

    __tablename__ = "media_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    path: Mapped[str] = mapped_column(String(2048), unique=True, nullable=False)
    fmt: Mapped[str] = mapped_column(String(16), nullable=False)  # epub, pdf, cbz, m4b...
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    # Scans compare mtime+size before re-parsing; hashing every file each pass is
    # far too slow on a large manga library.
    mtime: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    page_count: Mapped[int | None] = mapped_column(Integer)
    missing: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # KOReader's "binary" document hash (a partial MD5), which is how kosync
    # identifies a book. Computed at scan time for readable formats.
    koreader_hash: Mapped[str | None] = mapped_column(String(32), index=True)

    item: Mapped[Item] = relationship(back_populates="files")


class SeriesLink(Base):
    """"Read next": a series' sequel, prequel, spin-off, side story or adaptation.
    `target_id` is set when the other series is in a library here; otherwise
    `title` (and `anilist_id`) say what it is. Source: manual or anilist."""

    __tablename__ = "series_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), index=True, nullable=False)
    target_id: Mapped[int | None] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"))
    relation: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str | None] = mapped_column(String(512))
    anilist_id: Mapped[str | None] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(16), default="manual", nullable=False)
