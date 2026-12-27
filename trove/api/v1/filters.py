"""Item filters shared by the library view and smart shelves.

A smart shelf is just a saved set of these filters, so a rule a user can pick
in the library filter bar can also be saved as a shelf, and vice versa.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.sql.elements import ColumnElement

from trove.models import (
    Author,
    Item,
    ItemCredit,
    MediaFile,
    MediaType,
    ReadingProgress,
    ReadStatus,
    Series,
    Tag,
    item_tags,
)

FILTER_KEYS = (
    "q", "media_types", "library_ids", "statuses", "tags", "authors", "author_id",
    "formats", "added_within_days", "min_rating", "year_from", "year_to", "series_ids",
    "publishers", "languages",
)


def _list(value: Any) -> list:
    if value is None or value == "":
        return []
    if isinstance(value, list | tuple):
        return [v for v in value if v not in (None, "")]
    return [v for v in str(value).split(",") if v.strip()]


def conditions(user_id: int, f: dict[str, Any]) -> list[ColumnElement]:
    """SQL conditions on Item for the given filter values (unknown keys ignored)."""
    out: list[ColumnElement] = []
    q = (f.get("q") or "").strip()
    if q:
        pattern = f"%{q}%"
        author_match = select(ItemCredit.item_id).join(Author).where(Author.name.ilike(pattern))
        series_match = select(Series.id).where(Series.name.ilike(pattern))
        out.append(or_(Item.title.ilike(pattern), Item.subtitle.ilike(pattern),
                       Item.id.in_(author_match), Item.series_id.in_(series_match)))
    media = [MediaType(m) for m in _list(f.get("media_types")) if m in MediaType._value2member_map_]
    if media:
        out.append(Item.media_type.in_(media))
    libs = [int(x) for x in _list(f.get("library_ids"))]
    if libs:
        out.append(Item.library_id.in_(libs))
    series_ids = [int(x) for x in _list(f.get("series_ids"))]
    if series_ids:
        out.append(Item.series_id.in_(series_ids))
    tags = f.get("tags")
    # A comma with a space after it is part of a name, like "Fiction, romance".
    tags = [t for t in re.split(r",(?!\s)", tags) if t.strip()] if isinstance(tags, str) else _list(tags)
    if tags:
        out.append(Item.id.in_(
            select(item_tags.c.item_id).join(Tag, Tag.id == item_tags.c.tag_id).where(Tag.name.in_(tags))
        ))
    authors = _list(f.get("authors"))
    if authors:
        out.append(Item.id.in_(
            select(ItemCredit.item_id).join(Author).where(
                or_(*[Author.name.ilike(f"%{a}%") for a in authors])
            )
        ))
    if f.get("author_id"):
        out.append(Item.id.in_(select(ItemCredit.item_id).where(ItemCredit.author_id == int(f["author_id"]))))
    formats = [x.lower().lstrip(".") for x in _list(f.get("formats"))]
    if formats:
        out.append(exists().where(MediaFile.item_id == Item.id, MediaFile.fmt.in_(formats),
                                  MediaFile.missing.is_(False)))
    publishers = _list(f.get("publishers"))
    if publishers:
        out.append(Item.publisher.in_(publishers))
    languages = _list(f.get("languages"))
    if languages:
        out.append(func.lower(Item.language).in_([x.lower() for x in languages]))
    if f.get("added_within_days"):
        since = dt.datetime.now(dt.UTC) - dt.timedelta(days=int(f["added_within_days"]))
        out.append(Item.added_at >= since)
    if f.get("year_from"):
        out.append(Item.published_at >= dt.datetime(int(f["year_from"]), 1, 1, tzinfo=dt.UTC))
    if f.get("year_to"):
        out.append(Item.published_at < dt.datetime(int(f["year_to"]) + 1, 1, 1, tzinfo=dt.UTC))

    statuses = _list(f.get("statuses"))
    if statuses:
        mine = and_(ReadingProgress.item_id == Item.id, ReadingProgress.user_id == user_id)
        parts = []
        real = [ReadStatus(s) for s in statuses if s in ReadStatus._value2member_map_ and s != "unread"]
        if ReadStatus.READING in real:  # "In progress" in the apps, so a second time through belongs too
            real.append(ReadStatus.REREADING)
        if real:
            parts.append(exists().where(mine, ReadingProgress.status.in_(real)))
        if "unread" in statuses:
            parts.append(~exists().where(mine, ReadingProgress.status != ReadStatus.UNREAD))
        out.append(or_(*parts))
    if f.get("min_rating"):
        out.append(exists().where(ReadingProgress.item_id == Item.id, ReadingProgress.user_id == user_id,
                                  ReadingProgress.rating >= float(f["min_rating"])))
    return out
