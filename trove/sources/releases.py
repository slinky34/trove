"""Chapter release dates for comics and manga.

The home page's "New chapters" shelf sorts chapters by when they came out,
not when Trove found the file. Dates come, best first, from:

1. the source a series is followed on (MangaDex `publishAt`, an extension's
   `uploadDate`), already written into ComicInfo for new downloads;
2. MangaUpdates release listings, for series matched to MangaUpdates.

This job fills in chapters that have no date yet. It only ever fills gaps:
a date from the file or set by hand is left alone.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import time

import httpx
from sqlalchemy import select

from trove.config import get_settings
from trove.models import Item, MediaType, Series, SourceFollow
from trove.sources.mangadex import parse_release

log = logging.getLogger(__name__)

# A series that was looked up and still has undated chapters (a chapter the
# sources don't list) is not asked about again for this long.
RECHECK_SECONDS = 12 * 3600
_checked: dict[int, float] = {}
# Series looked up per run, so one big library doesn't flood MangaUpdates.
PER_RUN = 25


def _number(value) -> float | None:
    """'41', '41.5', '12-13' (a MangaUpdates range: the first) → float."""
    if value is None:
        return None
    m = re.match(r"\s*(\d+(?:\.\d+)?)", str(value))
    return float(m.group(1)) if m else None


async def _mangadex_dates(row: SourceFollow) -> dict[float, dt.datetime]:
    from trove.sources import mangadex

    out: dict[float, dt.datetime] = {}
    for ch in await mangadex.chapters(row.source_id, row.language):
        n, when = _number(ch.get("chapter")), parse_release(ch.get("published"))
        if n is not None and when:
            out.setdefault(n, when)
    return out


async def _extension_dates(row: SourceFollow) -> dict[float, dt.datetime]:
    from trove.extensions import client
    from trove.extensions.runtime import runtime
    from trove.sources.manga import _upload_date

    if not runtime.running:
        return {}
    out: dict[float, dt.datetime] = {}
    for ch in await client.chapters(int(row.source_id), refresh=False):
        n = ch.get("chapterNumber")
        when = _upload_date(ch)
        if n is not None and n >= 0 and when:
            out.setdefault(float(n), when)
    return out


async def mangaupdates_dates(series_id: str, pages: int = 2) -> dict[float, dt.datetime]:
    """Recent releases of one MangaUpdates series: chapter number → first release date.

    Only the newest pages are read: the point is "what came out lately", and
    older chapters keep whatever date (or none) they have.
    """
    settings = get_settings()
    out: dict[float, dt.datetime] = {}
    async with httpx.AsyncClient(
        timeout=20, headers={"user-agent": "Trove (+https://github.com/slinky34/trove)"}
    ) as client:
        for page in range(1, pages + 1):
            r = await client.post(
                f"{settings.mangaupdates_api_url}/releases/search",
                json={
                    "search": str(series_id),
                    "search_type": "series",
                    "page": page,
                    "perpage": 40,
                    "orderby": "date",
                    "asc": "desc",
                },
            )
            if r.status_code != 200:
                break
            results = (r.json() or {}).get("results") or []
            for hit in results:
                rec = hit.get("record") or {}
                n, when = _number(rec.get("chapter")), parse_release(rec.get("release_date"))
                # Several groups release the same chapter: keep the earliest date.
                if when is not None and when.year < 1990:
                    when = None  # placeholder dates like 1111-11-11
                if n is not None and when and (n not in out or when < out[n]):
                    out[n] = when
            if len(results) < 40:
                break
    return out


async def _follow_for(session, series: Series) -> SourceFollow | None:
    row = await session.scalar(select(SourceFollow).where(SourceFollow.series_id == series.id))
    if row is None:
        row = await session.scalar(
            select(SourceFollow).where(
                SourceFollow.library_id == series.library_id, SourceFollow.title == series.name
            )
        )
    return row


def _vague(when: dt.datetime | None) -> bool:
    """No date, or only a month: ComicInfo Year/Month without a Day reads as
    the 1st at midnight, which would put a whole month of chapters on one day."""
    return when is None or (when.day == 1 and when.hour == 0 and when.minute == 0 and when.second == 0)


async def fill_series(session, series: Series) -> int:
    """Date the undated (or month-only) chapters of one series. Returns how many changed."""
    items = [
        it
        for it in (
            await session.execute(
                select(Item).where(Item.series_id == series.id, Item.series_index.is_not(None))
            )
        ).scalars()
        if _vague(it.published_at)
    ]
    if not items:
        return 0
    dates: dict[float, dt.datetime] = {}
    row = await _follow_for(session, series)
    try:
        if row is not None and row.source == "mangadex":
            dates = await _mangadex_dates(row)
        elif row is not None and row.source.startswith("suwayomi:"):
            dates = await _extension_dates(row)
    except Exception as exc:  # noqa: BLE001 - fall back to MangaUpdates
        log.info("release dates from %s failed for %s: %s", row.source if row else "?", series.name, exc)
    if series.mangaupdates_id and str(series.mangaupdates_id).isdigit():
        try:
            for n, when in (await mangaupdates_dates(series.mangaupdates_id)).items():
                dates.setdefault(n, when)
        except httpx.HTTPError as exc:
            log.info("MangaUpdates releases failed for %s: %s", series.name, exc)
    changed = 0
    for item in items:
        when = dates.get(float(item.series_index))
        if when is None:
            continue
        current = item.published_at
        # A month-only date is only refined within its month: a different
        # month means the file and the source disagree, so leave the file's.
        if current is not None and (current.year, current.month) != (when.year, when.month):
            continue
        item.published_at = when
        changed += 1
    return changed


async def refresh_release_dates(force: bool = False) -> int:
    """Scheduled: date undated comic chapters, a few series per run."""
    from trove.db import session_scope

    now = time.monotonic()
    filled = 0
    async with session_scope() as session:
        rows = await session.execute(
            select(Item.series_id, Item.published_at).where(
                Item.media_type == MediaType.COMIC,
                Item.series_id.is_not(None),
                Item.series_index.is_not(None),
            )
        )
        wanted = sorted({sid for sid, when in rows if _vague(when)}, reverse=True)
        todo = [
            sid for sid in wanted if force or now - _checked.get(sid, -1e12) > RECHECK_SECONDS
        ][:PER_RUN]
        for sid in todo:
            _checked[sid] = now
            series = await session.get(Series, sid)
            if series is None:
                continue
            try:
                filled += await fill_series(session, series)
            except Exception as exc:  # noqa: BLE001 - one series never stops the rest
                log.info("release dates for %s failed: %s", series.name, exc)
            await session.commit()
    if filled:
        log.info("dated %d chapters from their release dates", filled)
    return filled
