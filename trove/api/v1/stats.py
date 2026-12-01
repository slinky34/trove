"""Reading statistics (Grimmory / Audiobookshelf / Kavita style) and the
duplicate finder (Calibre-Web-Automated style)."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove.api.deps import current_admin, current_user
from trove.db import get_session
from trove.models import (
    Author,
    Item,
    ItemCredit,
    MediaType,
    ReadingDay,
    ReadingProgress,
    ReadStatus,
    Tag,
    User,
)

router = APIRouter(tags=["stats"])


def _streaks(days: set[dt.date], today: dt.date) -> tuple[int, int]:
    """(current streak, longest streak) in days."""
    if not days:
        return 0, 0
    longest = run = 0
    prev: dt.date | None = None
    for d in sorted(days):
        run = run + 1 if prev is not None and (d - prev).days == 1 else 1
        longest = max(longest, run)
        prev = d
    current = 0
    d = today if today in days else today - dt.timedelta(days=1)
    while d in days:
        current += 1
        d -= dt.timedelta(days=1)
    return current, longest


@router.get("/stats")
async def my_stats(
    days: int = Query(default=365, ge=7, le=3660),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    today = dt.date.today()
    since = today - dt.timedelta(days=days - 1)

    rows = (
        await session.execute(
            select(ReadingDay.day, ReadingDay.seconds, Item.media_type)
            .join(Item, Item.id == ReadingDay.item_id)
            .where(ReadingDay.user_id == user.id, ReadingDay.day >= since)
        )
    ).all()
    per_day: dict[dt.date, float] = defaultdict(float)
    per_type: dict[str, float] = defaultdict(float)
    for day, seconds, mtype in rows:
        per_day[day] += seconds or 0
        per_type[getattr(mtype, "value", mtype)] += seconds or 0

    all_days = set(
        (await session.execute(select(ReadingDay.day).where(ReadingDay.user_id == user.id).distinct())).scalars()
    )
    current, longest = _streaks(all_days, today)

    finished = (
        await session.execute(
            select(ReadingProgress.finished_at, Item.media_type, Item.id)
            .join(Item, Item.id == ReadingProgress.item_id)
            .where(ReadingProgress.user_id == user.id, ReadingProgress.status == ReadStatus.FINISHED,
                   ReadingProgress.finished_at.is_not(None))
        )
    ).all()
    # Yearly goal (Goodreads / Grimmory style): books + audiobooks finished this year.
    import json as _json

    try:
        goal_target = int((_json.loads(user.preferences or "{}") or {}).get("reading_goal") or 0)
    except (ValueError, TypeError, _json.JSONDecodeError):
        goal_target = 0
    goal_done = sum(
        1 for at, mtype, _ in finished
        if at.year == today.year and getattr(mtype, "value", mtype) in ("book", "audiobook")
    )
    per_month: Counter[str] = Counter()
    finished_by_type: Counter[str] = Counter()
    finished_ids: list[int] = []
    for at, mtype, item_id in finished:
        per_month[at.strftime("%Y-%m")] += 1
        finished_by_type[getattr(mtype, "value", mtype)] += 1
        finished_ids.append(item_id)

    top_genres: list[dict[str, Any]] = []
    top_authors: list[dict[str, Any]] = []
    if finished_ids:
        g = await session.execute(
            select(Tag.name, func.count())
            .select_from(Tag)
            .join(Tag.items)
            .where(Item.id.in_(finished_ids), Tag.kind == "genre")
            .group_by(Tag.name)
            .order_by(func.count().desc())
            .limit(8)
        )
        top_genres = [{"name": n, "count": c} for n, c in g.all()]
        a = await session.execute(
            select(Author.id, Author.name, func.count(func.distinct(ItemCredit.item_id)))
            .join(ItemCredit, ItemCredit.author_id == Author.id)
            .where(ItemCredit.item_id.in_(finished_ids), ItemCredit.role.in_(("author", "writer")))
            .group_by(Author.id, Author.name)
            .order_by(func.count(func.distinct(ItemCredit.item_id)).desc())
            .limit(8)
        )
        top_authors = [{"id": i, "name": n, "count": c} for i, n, c in a.all()]

    in_progress = await session.scalar(
        select(func.count()).select_from(ReadingProgress)
        .where(ReadingProgress.user_id == user.id, ReadingProgress.status == ReadStatus.READING)
    )
    return {
        "since": since.isoformat(),
        "days": [{"day": d.isoformat(), "seconds": round(s)} for d, s in sorted(per_day.items())],
        "total_seconds": round(sum(per_day.values())),
        "by_type_seconds": {k: round(v) for k, v in per_type.items()},
        "streak": {"current": current, "longest": longest, "active_days": len(all_days)},
        "finished_total": len(finished),
        "finished_by_type": dict(finished_by_type),
        "finished_by_month": [{"month": m, "count": c} for m, c in sorted(per_month.items())],
        "in_progress": in_progress or 0,
        "goal": {"year": today.year, "target": goal_target, "done": goal_done},
        "top_genres": top_genres,
        "top_authors": top_authors,
    }


@router.get("/stats/history")
async def history(
    limit: int = Query(default=60, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> list[dict[str, Any]]:
    """Recent reading/listening, one row per item per day (newest first)."""
    rows = (
        await session.execute(
            select(ReadingDay, Item)
            .join(Item, Item.id == ReadingDay.item_id)
            .where(ReadingDay.user_id == user.id)
            .order_by(ReadingDay.day.desc(), ReadingDay.seconds.desc())
            .limit(limit)
        )
    ).all()
    ids = [i.id for _, i in rows]
    progress = {}
    if ids:
        progress = {
            p.item_id: p for p in (await session.execute(
                select(ReadingProgress).where(ReadingProgress.user_id == user.id, ReadingProgress.item_id.in_(ids))
            )).scalars()
        }
    return [
        {
            "day": d.day.isoformat(),
            "seconds": round(d.seconds or 0),
            "item_id": i.id,
            "title": i.title,
            "media_type": getattr(i.media_type, "value", i.media_type),
            "series_id": i.series_id,
            "percent": progress[i.id].percent if i.id in progress else None,
        }
        for d, i in rows
    ]


# -- duplicates -------------------------------------------------------------------


def _norm(text: str | None) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    text = re.sub(r"\(.*?\)|\[.*?\]", " ", text)
    text = re.sub(r"^(the|a|an)\s+", "", text.strip())
    return re.sub(r"[^a-z0-9]+", "", text)


@router.get("/duplicates")
async def duplicates(
    session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
) -> list[dict[str, Any]]:
    """Books and audiobooks that look like the same work: same ISBN, or same
    normalised title and first author within one media type. Comic chapters and
    podcast episodes are left out (they share titles by design)."""
    rows = (
        await session.execute(
            select(Item)
            .where(Item.media_type.in_((MediaType.BOOK, MediaType.AUDIOBOOK)))
            .options(selectinload(Item.credits).selectinload(ItemCredit.author), selectinload(Item.files))
        )
    ).scalars().all()
    groups: dict[tuple, list[Item]] = defaultdict(list)
    for item in rows:
        mtype = getattr(item.media_type, "value", item.media_type)
        authors = sorted((c for c in item.credits if c.role in ("author", "writer")), key=lambda c: c.position)
        first = _norm(authors[0].author.name) if authors else ""
        title = _norm(item.title)
        if not title:
            continue
        key = ("isbn", item.isbn13) if item.isbn13 else ("title", mtype, title, first)
        groups[key].append(item)
    # An ISBN group and a title group can be the same set; merge by item ids.
    seen: set[frozenset[int]] = set()
    out = []
    for key, items in groups.items():
        if len(items) < 2:
            continue
        ids = frozenset(i.id for i in items)
        if ids in seen:
            continue
        seen.add(ids)
        out.append({
            "reason": "Same ISBN" if key[0] == "isbn" else "Same title and author",
            "items": [
                {
                    "id": i.id,
                    "title": i.title,
                    "library_id": i.library_id,
                    "media_type": getattr(i.media_type, "value", i.media_type),
                    "authors": [c.author.name for c in i.credits if c.role in ("author", "writer")],
                    "formats": sorted({f.fmt for f in i.files}),
                    "size": sum(f.size_bytes for f in i.files),
                    "added_at": i.added_at.isoformat() if i.added_at else None,
                    "has_cover": bool(i.cover_path),
                }
                for i in sorted(items, key=lambda x: x.id)
            ],
        })
    return out


@router.post("/duplicates/merge")
async def merge_duplicates(
    body: dict[str, Any], session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
) -> dict[str, Any]:
    """Fold the files of `remove` items into `keep` (formats live together on one
    item, like Calibre), then delete the emptied items. Files are not touched on disk."""
    from trove.models import MediaFile

    keep_id = int(body.get("keep") or 0)
    remove_ids = [int(i) for i in body.get("remove") or [] if int(i) != keep_id]
    keep = await session.get(Item, keep_id)
    if keep is None or not remove_ids:
        raise HTTPException(400, "Pick one item to keep and at least one to merge into it")
    moved = 0
    for rid in remove_ids:
        other = await session.get(Item, rid, options=[selectinload(Item.files)])
        if other is None:
            continue
        for f in list(other.files):
            await session.execute(
                MediaFile.__table__.update().where(MediaFile.id == f.id).values(item_id=keep.id)
            )
            moved += 1
        # Carry reading progress over when the kept item has none for that user.
        progs = (await session.execute(select(ReadingProgress).where(ReadingProgress.item_id == rid))).scalars().all()
        for p in progs:
            has = await session.scalar(
                select(ReadingProgress.id).where(ReadingProgress.item_id == keep.id, ReadingProgress.user_id == p.user_id)
            )
            if not has:
                await session.execute(
                    ReadingProgress.__table__.update().where(ReadingProgress.id == p.id).values(item_id=keep.id)
                )
        await session.execute(Item.__table__.delete().where(Item.id == rid))
    await session.commit()
    session.expunge_all()
    return {"kept": keep_id, "files_moved": moved, "removed": remove_ids}


# -- library health ---------------------------------------------------------------


@router.get("/library-health")
async def library_health(
    session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
) -> dict[str, Any]:
    """Things worth fixing: missing files, books without covers or metadata,
    empty series and requests stuck in processing."""
    from trove.models import MediaFile, MediaRequest, Series

    missing = (
        await session.execute(
            select(MediaFile.path, Item.id, Item.title)
            .join(Item, Item.id == MediaFile.item_id)
            .where(MediaFile.missing.is_(True))
            .order_by(Item.sort_title)
            .limit(200)
        )
    ).all()
    no_cover = (
        await session.execute(
            select(Item.id, Item.title)
            .where(Item.media_type.in_((MediaType.BOOK, MediaType.AUDIOBOOK)), Item.cover_path.is_(None))
            .order_by(Item.sort_title)
            .limit(200)
        )
    ).all()
    no_meta = (
        await session.execute(
            select(Item.id, Item.title)
            .where(
                Item.media_type.in_((MediaType.BOOK, MediaType.AUDIOBOOK)),
                Item.metadata_source.is_(None),
                Item.description.is_(None),
            )
            .order_by(Item.sort_title)
            .limit(200)
        )
    ).all()
    empty_series = (
        await session.execute(
            select(Series.id, Series.name)
            .where(~Series.id.in_(select(Item.series_id).where(Item.series_id.is_not(None))))
            .order_by(Series.name)
            .limit(200)
        )
    ).all()
    stuck_cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=2)
    stuck = (
        await session.execute(
            select(MediaRequest.id, MediaRequest.title, MediaRequest.updated_at)
            .where(MediaRequest.status == "processing", MediaRequest.updated_at < stuck_cutoff)
            .limit(100)
        )
    ).all()
    return {
        "missing_files": [{"path": p, "item_id": i, "title": t} for p, i, t in missing],
        "no_cover": [{"item_id": i, "title": t} for i, t in no_cover],
        "no_metadata": [{"item_id": i, "title": t} for i, t in no_meta],
        "empty_series": [{"series_id": i, "name": n} for i, n in empty_series],
        "stuck_requests": [{"id": i, "title": t, "since": u.isoformat() if u else None} for i, t, u in stuck],
    }


@router.post("/library-health/clean")
async def library_health_clean(
    body: dict[str, Any], session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
) -> dict[str, int]:
    """`{"missing_files": true}` forgets vanished files (the items keep their other
    files); `{"empty_series": true}` deletes series with no items. Nothing on disk
    is touched."""
    from trove.models import MediaFile, Series

    out = {"missing_files": 0, "empty_series": 0}
    if body.get("missing_files"):
        r = await session.execute(MediaFile.__table__.delete().where(MediaFile.missing.is_(True)))
        out["missing_files"] = r.rowcount or 0
    if body.get("empty_series"):
        from trove.models import PodcastFeed, SourceFollow

        keep = select(PodcastFeed.series_id).where(PodcastFeed.series_id.is_not(None)).union(
            select(SourceFollow.series_id).where(SourceFollow.series_id.is_not(None))
        )
        r = await session.execute(
            Series.__table__.delete().where(
                ~Series.id.in_(select(Item.series_id).where(Item.series_id.is_not(None))),
                ~Series.id.in_(keep),
            )
        )
        out["empty_series"] = r.rowcount or 0
    await session.commit()
    return out


async def _fill_covers_bg() -> None:
    import logging

    from trove import activity
    from trove.db import session_scope
    from trove.metadata import EnrichmentService

    with activity.task("covers", "Finding missing covers"):
        try:
            async with session_scope() as session:
                found = await EnrichmentService(session).fill_missing_covers()
            logging.getLogger(__name__).info("cover search: %d found", found)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("cover search failed")


@router.post("/library-health/covers", status_code=202)
async def find_missing_covers(background: BackgroundTasks, _: User = Depends(current_admin)) -> dict[str, bool]:
    """Look for covers for books/audiobooks without one (runs in the background)."""
    background.add_task(_fill_covers_bg)
    return {"started": True}
