"""Libraries (mounted folders) and the scan jobs that index them."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from trove.models.base import Base, MediaType, ScanStatus, TimestampMixin


class Library(Base, TimestampMixin):
    """A mounted folder plus the rules for interpreting what is inside it.

    Trove treats library paths as read-only: nothing is ever written back into a
    user's media tree. Covers and derived data live under the data dir instead.
    """

    __tablename__ = "libraries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    path: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    media_type: Mapped[MediaType] = mapped_column(
        Enum(MediaType, native_enum=False, length=16), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Include this library when metadata enrichment is explicitly requested.
    # Scans never consult a provider regardless of this flag; it exists so an
    # operator can exclude a library from a bulk "fetch metadata" run.
    fetch_metadata: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Comma-separated overrides; empty means "the parser defaults for this media type".
    extensions: Mapped[str | None] = mapped_column(String(512))
    # An emoji shown for the library in the sidebar (None = the media type's icon).
    icon: Mapped[str | None] = mapped_column(String(16))
    # JSON {"order": [provider, …] | null, "fill_gaps": bool}: this library's own
    # metadata sources, best first (null = the default for its media type).
    metadata_sources: Mapped[str | None] = mapped_column(Text)
    last_scan_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # This library's own Bookdrop folder: anything put there imports into this library.
    bookdrop_path: Mapped[str | None] = mapped_column(String(1024))

    scans: Mapped[list[ScanJob]] = relationship(
        back_populates="library", cascade="all, delete-orphan"
    )


class ScanJob(Base, TimestampMixin):
    __tablename__ = "scan_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    library_id: Mapped[int] = mapped_column(
        ForeignKey("libraries.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[ScanStatus] = mapped_column(
        Enum(ScanStatus, native_enum=False, length=16),
        default=ScanStatus.QUEUED,
        nullable=False,
    )
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    files_seen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_added: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_removed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    errors: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    message: Mapped[str | None] = mapped_column(Text)

    library: Mapped[Library] = relationship(back_populates="scans")
