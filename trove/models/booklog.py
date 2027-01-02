"""Everyone's own record of what they read: books here, and books Trove doesn't have."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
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


class LogBook(Base, TimestampMixin):
    """One book in one person's reading log.

    With an `item_id` it is a book or audiobook in a library: its status, rating, review and
    dates belong to `ReadingProgress`, and the columns here copy them (`trove/booklog.py` keeps
    them the same). Without one it is a paper book, a library loan, or a book since deleted from
    Trove, and this row is all there is.
    """

    __tablename__ = "log_books"
    __table_args__ = (UniqueConstraint("user_id", "item_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id", ondelete="SET NULL"), index=True)

    title: Mapped[str] = mapped_column(String(1024), nullable=False)
    authors: Mapped[str | None] = mapped_column(Text)  # JSON list of names
    isbn13: Mapped[str | None] = mapped_column(String(20), index=True)
    # paper | ebook | audiobook
    format: Mapped[str] = mapped_column(String(16), default="paper", nullable=False)
    # Yours when you set it; for a book in a library the library's own number otherwise.
    page_count: Mapped[int | None] = mapped_column(Integer)
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    published_year: Mapped[int | None] = mapped_column(Integer)
    series_name: Mapped[str | None] = mapped_column(String(512))
    series_index: Mapped[float | None] = mapped_column(Float)
    genres: Mapped[str | None] = mapped_column(Text)  # JSON list
    cover_path: Mapped[str | None] = mapped_column(String(512))

    status: Mapped[ReadStatus] = mapped_column(
        Enum(ReadStatus, native_enum=False, length=16), default=ReadStatus.UNREAD, index=True, nullable=False)
    percent: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    rating: Mapped[float | None] = mapped_column(Float)
    review: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    # Only ever here, for every book.
    notes: Mapped[str | None] = mapped_column(Text)  # private, unlike the review
    moods: Mapped[str | None] = mapped_column(Text)  # JSON list
    pace: Mapped[str | None] = mapped_column(String(16))
    driven: Mapped[str | None] = mapped_column(String(16))  # plot | character | mix
    traits: Mapped[str | None] = mapped_column(Text)  # JSON {trait: yes | complicated | no}
    warnings: Mapped[str | None] = mapped_column(Text)  # JSON {warning: graphic | moderate | minor}
    queue: Mapped[int | None] = mapped_column(Integer)  # place in Up next

    reads: Mapped[list[LogRead]] = relationship(
        back_populates="book", cascade="all, delete-orphan", passive_deletes=True, order_by="LogRead.id")
    entries: Mapped[list[LogEntry]] = relationship(
        back_populates="book", cascade="all, delete-orphan", passive_deletes=True,
        order_by="LogEntry.at.desc(), LogEntry.id.desc()")


class LogRead(Base):
    """One time through a book. Still going while it has no `ended_on`."""

    __tablename__ = "log_reads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("log_books.id", ondelete="CASCADE"), index=True, nullable=False)
    started_on: Mapped[dt.date | None] = mapped_column(Date)
    ended_on: Mapped[dt.date | None] = mapped_column(Date, index=True)
    # reading | finished | abandoned. Finished with no date: read, but nobody remembers when.
    outcome: Mapped[str] = mapped_column(String(16), default="reading", nullable=False)

    book: Mapped[LogBook] = relationship(back_populates="reads")


class LogEntry(Base):
    """A line in the reading journal."""

    __tablename__ = "log_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("log_books.id", ondelete="CASCADE"), index=True, nullable=False)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    percent: Mapped[float | None] = mapped_column(Float)
    page: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)

    book: Mapped[LogBook] = relationship(back_populates="entries")
