"""Declarative base plus the small mixins every table shares."""

from __future__ import annotations

import datetime as dt
import enum

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Explicit naming so Alembic can autogenerate constraint changes on SQLite,
# which cannot ALTER a constraint it cannot name.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class TimestampMixin:
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=utcnow, nullable=False
    )


class MediaType(str, enum.Enum):
    """What a library holds. Drives which parser and which reader UI is used."""

    BOOK = "book"
    AUDIOBOOK = "audiobook"
    COMIC = "comic"  # covers comics, manga, manhwa, manhua
    PODCAST = "podcast"
    # Not used any more: music moved to an app of its own after 0.41. Libraries of this kind
    # stay in the database, out of sight (see `api/access.py`), and so do the `music_*` tables.
    MUSIC = "music"


class ReadStatus(str, enum.Enum):
    UNREAD = "unread"
    READING = "reading"
    FINISHED = "finished"
    ABANDONED = "abandoned"
    WANT_TO_READ = "want_to_read"
    REREADING = "rereading"
    ON_HOLD = "on_hold"
    SKIMMED = "skimmed"


class ScanStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
