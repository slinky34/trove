"""Series-centric browsing for comics, manga and manhwa (Kavita-style).

A series page groups its files into Volumes, Chapters and Specials, tracks how
much of it this user has read, and knows which file to continue with.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove.api.deps import current_admin, current_user, current_user_or_query_token, series_editor
from trove.api.v1.items import _progress_map, _to_out
from trove.covers import cover_path, store_cover
from trove.db import get_session
from trove.homelibs import left_off
from trove.models import (
    Item,
    ItemCredit,
    MediaType,
    ReadingProgress,
    ReadStatus,
    Series,
    Tag,
    User,
    item_tags,
)
from trove.reading import DONE, IN_PROGRESS, finish

router = APIRouter(prefix="/series", tags=["series"])

_VOL = re.compile(r"(?:^|[\s_\-\[(.])(?:v|vol\.?|volume)\s*(\d+(?:\.\d+)?)", re.I)
_CH = re.compile(r"(?:^|[\s_\-\[(.])(?:c|ch\.?|chap\.?|chapter|#|ep\.?|episode)\s*(\d+(?:\.\d+)?)", re.I)
_SPECIAL = re.compile(r"\b(special|extra|omake|one[\s\-]?shot|bonus|bounus|bouns|side[\s\-]?stor(?:y|ies)|side(?=[\s._\-]*\d)|prologue|sp\d*)\b", re.I)
# Side stories, extras and specials keep their own number: "Side Story 3", "Extra 2".
_SIDE_NUM = re.compile(r"\b(?:side[\s\-]?stor(?:y|ies)|side|extra|special|bonus|bounus|bouns|omake|sp)[\s._\-]*#?\s*(\d+(?:\.\d+)?)", re.I)


def classify(item: Item) -> dict[str, Any]:
    """{'kind': volume|chapter|special, 'volume': n?, 'number': n?}."""
    if getattr(item, "chapter_kind", None) in ("volume", "chapter", "special"):
        # Set by hand on the series page: trust it over the file name.
        return {
            "kind": item.chapter_kind,
            "volume": item.volume_number,
            "number": item.series_index,
        }
    names = [item.title] + [Path(f.path).stem for f in item.files[:1]]
    text = " ".join(names)
    vol = next((float(m.group(1)) for n in names if (m := _VOL.search(n))), None)
    ch = next((float(m.group(1)) for n in names if (m := _CH.search(n))), None)
    side = bool(_SPECIAL.search(text))
    title_side = _SIDE_NUM.search(item.title or "")
    if title_side and not _CH.search(item.title or ""):
        # The title itself says "side.1" / "Side Story 2": that's the side
        # story's own number, not main chapter 1 (which a file name like
        # "c001 side.1" would otherwise suggest).
        return {"kind": "special", "volume": vol, "number": float(title_side.group(1)), "side": True}
    if side and ch is None:
        m = _SIDE_NUM.search(text)
        return {"kind": "special", "volume": vol, "number": float(m.group(1)) if m else None, "side": True}
    if ch is not None:
        # A numbered side story ("Episode 101 (Side Story 1)") stays in the
        # chapter run, in its place, marked as a side story.
        return {"kind": "chapter", "volume": vol, "number": ch, "side": side}
    if vol is not None:
        return {"kind": "volume", "volume": vol, "number": vol}
    if item.series_index is not None:
        return {"kind": "chapter", "volume": None, "number": item.series_index}
    # A bare number once the series name is taken off: "Can't Think Straight 132",
    # "Can't Think Straight - 132", "132".
    series = item.__dict__.get("series")  # only if already loaded (no lazy load in async)
    bare = _bare_number(names, series.name if series is not None else None)
    if bare is not None:
        return {"kind": "chapter", "volume": None, "number": bare}
    return {"kind": "special", "volume": None, "number": None}


_BARE = re.compile(r"^#?(\d+(?:\.\d+)?)$")


def _norm(t: str) -> str:
    return re.sub(r"[^0-9a-z.#]+", " ", t.casefold()).strip(" .")


def _bare_number(names: list[str], series_name: str | None) -> float | None:
    sn = _norm(series_name or "")
    for n in names:
        rest = _norm(n or "")
        if sn and rest.startswith(sn):
            rest = rest[len(sn):].strip(" .")
        if m := _BARE.match(rest):
            return float(m.group(1))
    return None


def _released(entry: dict) -> dt.datetime:
    when = entry["published_at"] or entry["added_at"]
    return when if when.tzinfo else when.replace(tzinfo=dt.UTC)


def _order(entry: dict) -> tuple:
    """Reading order: volumes, then chapters, then specials; by number. With the
    publisher's official order, chapters follow it (side stories in place)."""
    rank = {"volume": 0, "chapter": 1, "special": 2}[entry["kind"]]
    official = entry.get("official_order")
    if official is not None and entry["kind"] == "chapter":
        return (rank, official, "")
    num = entry["number"] if entry["number"] is not None else 1e9
    return (rank, num, entry["title"].lower())


async def _items(session: AsyncSession, series_id: int) -> list[Item]:
    rows = await session.execute(
        select(Item)
        .where(Item.series_id == series_id)
        .options(
            selectinload(Item.credits).selectinload(ItemCredit.author),
            selectinload(Item.files),
            selectinload(Item.series),
            selectinload(Item.tags),
        )
    )
    return list(rows.scalars().unique())


def _is_read(p: ReadingProgress | None) -> bool:
    return p is not None and p.status in DONE


async def _stats(session: AsyncSession, user_id: int, series_ids: list[int]) -> dict[int, dict]:
    """Per series: item count, read count, in-progress, last added, cover item."""
    if not series_ids:
        return {}
    rows = await session.execute(
        select(Item.series_id, func.count(Item.id), func.max(Item.added_at), func.min(Item.id),
               func.max(func.coalesce(Item.published_at, Item.added_at)))
        .where(Item.series_id.in_(series_ids))
        .group_by(Item.series_id)
    )
    out = {sid: {"count": c, "last_added": last, "last_released": released, "first_item": first, "read": 0, "reading": False}
           for sid, c, last, first, released in rows.all()}
    prog = await session.execute(
        select(Item.series_id, ReadingProgress.status, func.count())
        .join(ReadingProgress, ReadingProgress.item_id == Item.id)
        .where(Item.series_id.in_(series_ids), ReadingProgress.user_id == user_id)
        .group_by(Item.series_id, ReadingProgress.status)
    )
    for sid, status, n in prog.all():
        if sid not in out:
            continue
        if status in DONE:
            out[sid]["read"] += n
        elif status in IN_PROGRESS:
            out[sid]["reading"] = True
    # Cover: the lowest-numbered file is usually volume/chapter 1.
    firsts = await session.execute(
        select(Item.series_id, Item.id)
        .where(Item.series_id.in_(series_ids), Item.cover_path.is_not(None))
        .order_by(Item.series_id, Item.series_index.is_(None), Item.series_index, Item.sort_title)
    )
    seen: set[int] = set()
    for sid, iid in firsts.all():
        if sid not in seen and sid in out:
            out[sid]["first_item"] = iid
            seen.add(sid)
    return out


def _site_of(url: str | None) -> str | None:
    from trove.officialorder import site_of

    return site_of(url) if url else None


def _series_out(s: Series, st: dict) -> dict[str, Any]:
    count = st.get("count", 0)
    read = min(st.get("read", 0), count)
    return {
        "id": s.id,
        "library_id": s.library_id,
        "name": s.name,
        "status": s.status,
        "item_count": count,
        "read_count": read,
        "unread_count": count - read,
        "in_progress": bool(st.get("reading")) or (0 < read < count),
        "percent": round(read / count * 100, 1) if count else 0.0,
        "last_added": st.get("last_added"),
        "last_released": st.get("last_released"),
        "has_cover": bool(s.cover_path or st.get("first_item")),
        "updated_at": s.updated_at,
        "official_url": s.official_url,
        "official_site": _site_of(s.official_url),
    }


@router.get("")
async def list_series(
    library_id: int | None = None,
    q: str | None = Query(default=None, max_length=200),
    sort: str = Query("name", pattern="^(name|added|updated|released)$"),
    read: str | None = Query(default=None, pattern="^(unread|reading|read)$"),
    genre: str | None = None,
    status: str | None = None,
    home: bool = Query(default=False, description="For the home screen: leave out the libraries kept off it"),
    limit: int = Query(60, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict:
    stmt = select(Series)
    from trove.api.access import allowed_libraries

    if (allowed := allowed_libraries(user)) is not None:
        stmt = stmt.where(Series.library_id.in_(allowed or [-1]))
    from trove.api.access import blocked_tags, library_condition

    if blocked_tags(user):
        # Only series with at least one item the user may see.
        stmt = stmt.where(Series.id.in_(select(Item.series_id).where(library_condition(user))))
    if library_id is not None:
        stmt = stmt.where(Series.library_id == library_id)
    elif home and (off := await left_off(session, user)):
        stmt = stmt.where(Series.library_id.not_in(off))
    if q:
        stmt = stmt.where(Series.name.ilike(f"%{q.strip()}%"))
    if status:
        stmt = stmt.where(Series.status == status)
    if genre:
        tagged = (
            select(Item.series_id)
            .join(item_tags, item_tags.c.item_id == Item.id)
            .join(Tag, Tag.id == item_tags.c.tag_id)
            .where(Tag.name == genre)
        )
        stmt = stmt.where(Series.id.in_(tagged))
    series = list((await session.execute(stmt)).scalars())
    stats = await _stats(session, user.id, [s.id for s in series])
    rows = [_series_out(s, stats.get(s.id, {})) for s in series if stats.get(s.id, {}).get("count")]
    if read == "unread":
        rows = [r for r in rows if r["read_count"] == 0 and not r["in_progress"]]
    elif read == "reading":
        rows = [r for r in rows if r["in_progress"]]
    elif read == "read":
        rows = [r for r in rows if r["item_count"] and r["read_count"] >= r["item_count"]]
    epoch = dt.datetime.min.replace(tzinfo=dt.UTC)

    def _when(value):
        if value is None:
            return epoch
        return value if value.tzinfo else value.replace(tzinfo=dt.UTC)

    if sort == "released":
        rows.sort(key=lambda r: _when(r["last_released"]), reverse=True)
    elif sort == "added":
        rows.sort(key=lambda r: _when(r["last_added"]), reverse=True)
    elif sort == "updated":
        rows.sort(key=lambda r: _when(r["updated_at"]), reverse=True)
    else:
        rows.sort(key=lambda r: r["name"].lower())
    return {"total": len(rows), "offset": offset, "limit": limit, "items": rows[offset : offset + limit]}


@router.get("/genres")
async def genres(library_id: int | None = None, session: AsyncSession = Depends(get_session),
                 _: User = Depends(current_user)) -> list[str]:
    stmt = (
        select(Tag.name)
        .join(item_tags, item_tags.c.tag_id == Tag.id)
        .join(Item, Item.id == item_tags.c.item_id)
        .where(Item.series_id.is_not(None))
        .distinct()
        .order_by(Tag.name)
    )
    if library_id is not None:
        stmt = stmt.where(Item.library_id == library_id)
    return list((await session.execute(stmt)).scalars())


@router.get("/{series_id}")
async def series_detail(series_id: int, session: AsyncSession = Depends(get_session),
                        user: User = Depends(current_user)) -> dict:
    s = await session.get(Series, series_id)
    from trove.api.access import allowed_libraries, owns_library

    allowed = allowed_libraries(user)
    if s is None or (allowed is not None and s.library_id not in allowed):
        raise HTTPException(404, "Series not found")
    items = await _items(session, series_id)
    from trove.api.access import blocked_tags, library_condition

    if blocked_tags(user):
        ok = set((await session.execute(
            select(Item.id).where(Item.series_id == series_id, library_condition(user)))).scalars())
        items = [i for i in items if i.id in ok]
        if not items:
            raise HTTPException(404, "Series not found")
    progress = await _progress_map(session, user.id, [i.id for i in items])
    entries = []
    for it in items:
        c = classify(it)
        out = _to_out(it, progress.get(it.id)).model_dump()
        out.update(kind=c["kind"], volume=c["volume"], number=c["number"], side=bool(c.get("side")),
                   read=_is_read(progress.get(it.id)),
                   streamed=(it.guid or "").startswith("ext:") and not out["formats"],
                   official_order=it.official_order, official_title=it.official_title)
        if out["kind"] == "special" and _norm(out["title"] or "") == _norm(s.name or ""):
            # Titled just with the series name: say which file it is instead.
            stem = next((Path(f.path).stem for f in it.files if not f.missing), None)
            out["title"] = stem if stem and _norm(stem) != _norm(s.name or "") else "Untitled extra"
        if it.official_order is not None and out["kind"] == "special":
            # The publisher puts this side story inside the chapter run: so do we.
            out["kind"] = "chapter"
            out["side"] = True
        entries.append(out)
    entries.sort(key=_order)
    if items and all(it.media_type == MediaType.PODCAST for it in items):
        # A show: one list of episodes, newest first, whatever numbers are in their titles.
        for e in entries:
            e.update(kind="special", number=None, side=False)
        entries.sort(key=_released, reverse=True)

    # Continue: the in-progress file read most recently, else the first unread.
    reading = [e for e in entries if e["progress"] and e["progress"]["status"] in IN_PROGRESS]
    reading.sort(key=lambda e: e["progress"]["last_read_at"] or "", reverse=True)
    # Main-story volumes and chapters come before side stories and extras.
    nxt = reading[0] if reading else (
        next((e for e in entries if not e["read"] and e["kind"] != "special" and not e.get("side")), None)
        or next((e for e in entries if not e["read"]), None)
    )

    writers = list(dict.fromkeys(a for e in entries for a in e["authors"]))
    artists = list(dict.fromkeys(
        c.author.name for it in items for c in it.credits if c.role in ("artist", "illustrator")
    ))
    tags = list(dict.fromkeys(t.name for it in items for t in it.tags))
    years = sorted({it.published_at.year for it in items if it.published_at})
    publisher = next((it.publisher for it in items if it.publisher), None)
    description = s.description or next((it.description for it in items if it.description), None)
    stats = (await _stats(session, user.id, [series_id])).get(series_id, {})
    from trove.models import SourceFollow

    follow = await session.scalar(select(SourceFollow).where(SourceFollow.series_id == series_id))
    from trove.api.access import can_upload_chapters
    from trove.sources import settings as source_settings

    everyone = bool((await source_settings.load(session)).get("chapter_upload_everyone"))
    from trove.models import Library

    lib = await session.get(Library, s.library_id)
    media = lib.media_type.value if lib is not None and hasattr(lib.media_type, "value") else str(lib.media_type) if lib else "comic"
    archives = {"cbz", "zip", "cbr", "rar", "cb7", "7z"}
    if any(e["streamed"] or e["media_type"] == "comic" or archives & set(e["formats"]) for e in entries):
        media = "comic"  # comics kept in a book library are still chapters
    if media != "comic":
        # A book or audiobook series: its entries are books, not chapters.
        for e in entries:
            if e["kind"] == "chapter":
                e["kind"] = "volume"
    continue_label = _label(nxt) if nxt else None
    if nxt and media != "comic":
        continue_label = f"Book {_num(nxt['number'])}" if nxt["number"] is not None else nxt["title"]
    return {
        "media_type": media,
        "mine": owns_library(user, s.library_id),
        "can_upload": media == "comic" and can_upload_chapters(user, s.library_id, everyone),
        "follow": {
            "id": follow.id, "download_mode": follow.download_mode, "source": follow.source,
            "state": follow.state, "auto_update": follow.auto_update,
        } if follow else None,
        **_series_out(s, stats),
        "description": description,
        "writers": writers[:10],
        "artists": artists[:10],
        "genres": tags[:20],
        "publisher": publisher,
        "year_start": years[0] if years else None,
        "year_end": years[-1] if years else None,
        "language": next((it.language for it in items if it.language), None),
        "mangaupdates_id": s.mangaupdates_id,
        "anilist_id": s.anilist_id,
        "official_url": s.official_url,
        "continue_item_id": nxt["id"] if nxt else None,
        "continue_label": continue_label,
        "volumes": [e for e in entries if e["kind"] == "volume"],
        "chapters": [e for e in entries if e["kind"] == "chapter"],
        "specials": [e for e in entries if e["kind"] == "special"],
        "missing": {
            "volumes": missing_numbers([e["number"] for e in entries if e["kind"] == "volume"], s.total_volumes),
            "chapters": missing_numbers([e["number"] for e in entries if e["kind"] == "chapter" and not e.get("side")]),
        },
    }


def missing_numbers(numbers: list, total: int | None = None) -> list[str]:
    """Whole numbers absent between the first and last you have (or up to the
    series' known total), as compact ranges: ["3", "7–9"]. Half chapters (6.5)
    are extras, never counted as missing."""
    have = {int(n) for n in numbers if isinstance(n, int | float) and float(n).is_integer()}
    if not have:
        return []
    lo, hi = min(min(have), 1), max(max(have), total or 0)
    gaps = [n for n in range(lo, hi + 1) if n not in have and n > 0]
    if len(gaps) > 500:
        return []
    out: list[str] = []
    start = prev = None
    for n in gaps + [None]:
        if start is None:
            start = prev = n
            continue
        if n is not None and n == prev + 1:
            prev = n
            continue
        out.append(str(start) if start == prev else f"{start}–{prev}")
        start = prev = n
    return out


def _num(n: Any) -> str:
    return (f"{n:g}" if isinstance(n, float) else str(n)) if n is not None else ""


def _label(e: dict) -> str:
    num = _num(e["number"])
    if e["kind"] == "volume":
        return f"Vol. {num}"
    if e["kind"] == "chapter":
        return f"Ch. {num}"
    # Specials: just the short name ("bonus.1"), not the whole episode title.
    title = (e["title"] or "").split(" : ")[0].split(": ")[0].strip()
    return title if len(title) <= 40 else title[:39].rstrip() + "…"


@router.get("/{series_id}/cover")
async def series_cover(series_id: int, w: int | None = Query(default=None, ge=64, le=2000),
                       session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user_or_query_token)) -> FileResponse:
    s = await session.get(Series, series_id)
    if s is None:
        raise HTTPException(404)
    path = cover_path(s.cover_path)
    if path is None:
        stats = (await _stats(session, user.id, [series_id])).get(series_id, {})
        item = await session.get(Item, stats.get("first_item") or 0)
        path = cover_path(item.cover_path) if item else None
    if path is None:
        raise HTTPException(404, "No cover")
    if w:
        import asyncio

        from trove.covers import resized

        path = await asyncio.to_thread(resized, path, w)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


class ReadMark(BaseModel):
    read: bool
    item_ids: list[int] | None = None


@router.post("/{series_id}/read")
async def mark_read(series_id: int, body: ReadMark, background: BackgroundTasks,
                    session: AsyncSession = Depends(get_session),
                    user: User = Depends(current_user)) -> dict:
    """Mark the whole series (or the given files) read or unread."""
    ids = [i.id for i in await _items(session, series_id)]
    if body.item_ids is not None:
        ids = [i for i in ids if i in set(body.item_ids)]
    existing = await _progress_map(session, user.id, ids)
    now = dt.datetime.now(dt.UTC)
    for iid in ids:
        p = existing.get(iid)
        if p is None:
            if not body.read:
                continue
            p = ReadingProgress(user_id=user.id, item_id=iid, started_at=now)
            session.add(p)
        if body.read:
            finish(p, now)
            p.percent = 100.0
        else:
            p.status, p.percent, p.page, p.finished_at, p.locator = ReadStatus.UNREAD, 0.0, 0, None, None
        p.last_read_at, p.source = now, "web"
    await session.commit()
    if body.read and ids:
        from trove import tracking

        background.add_task(tracking.sync_in_background, user.id, ids[0])
    return {"updated": len(ids)}


class SeriesPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    status: str | None = None
    # AniList media id (for progress sync); blank clears it.
    anilist_id: str | None = None


@router.patch("/{series_id}")
async def update_series(series_id: int, body: SeriesPatch, session: AsyncSession = Depends(get_session),
                        user: User = Depends(series_editor)) -> dict:
    s = await session.get(Series, series_id)
    if s is None:
        raise HTTPException(404)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(s, field, value or None)
    if body.name:
        from trove.scanner.parsers.base import sort_title_for

        s.sort_name = sort_title_for(body.name)
    await session.commit()
    return await series_detail(series_id, session, user)


@router.post("/{series_id}/cover")
async def set_series_cover(series_id: int, request: Request, session: AsyncSession = Depends(get_session),
                           _: User = Depends(series_editor)) -> dict:
    """Replace the series cover: an uploaded image (raw body) or {"url": "..."}."""
    from trove.metadata.service import fetch_image

    s = await session.get(Series, series_id)
    if s is None:
        raise HTTPException(404)
    if request.headers.get("content-type", "").startswith("application/json"):
        url = str((await request.json()).get("url") or "")
        if not url.startswith(("http://", "https://")):
            raise HTTPException(400, "Give an http(s) image URL")
        data = await fetch_image(url)
        if not data:
            raise HTTPException(400, "Couldn't download an image from that link")
    else:
        data = await request.body()
    if not data or len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "That isn't a usable image (max 15 MB)")
    path = store_cover(f"series-{s.id}-{len(data)}", data, ".jpg")
    if path is None:
        raise HTTPException(400, "That isn't a usable image")
    s.cover_path = path
    await session.commit()
    return {"ok": True}


# -- series metadata -------------------------------------------------------------------


@router.get("/{series_id}/matches")
async def series_matches(series_id: int, q: str | None = None, with_errors: bool = False,
                         session: AsyncSession = Depends(get_session),
                         user: User = Depends(current_user)):
    from trove.api.v1.metadata import _match_fields, _not_connected
    from trove.metadata import EnrichmentService
    from trove.metadata.providers import ProviderNotConnected
    from trove.models import Library

    s = await session.get(Series, series_id)
    if s is None:
        raise HTTPException(404)
    library = await session.get(Library, s.library_id)
    service = EnrichmentService(session)
    try:
        matches = await service.search(library.media_type, q or s.name, None, 10, user.id, library_id=s.library_id)
    except ProviderNotConnected as exc:
        raise _not_connected(exc) from exc
    await session.commit()
    out = [_match_fields(m) for m in matches[:30]]
    if with_errors:
        return {"matches": out, "errors": list(dict.fromkeys(service.errors))}
    return out


class SeriesApply(BaseModel):
    provider: str
    remote_id: str


@router.post("/{series_id}/apply")
async def series_apply(series_id: int, body: SeriesApply, session: AsyncSession = Depends(get_session),
                       user: User = Depends(series_editor)) -> dict:
    """Apply a provider record to the series and its files (writers, genres)."""
    from trove.metadata import EnrichmentService
    from trove.metadata.service import fetch_image

    s = await session.get(Series, series_id)
    if s is None:
        raise HTTPException(404)
    service = EnrichmentService(session)
    match = await service.get(body.provider, body.remote_id, user.id)
    if match is None:
        raise HTTPException(404, "Provider has no record with that id")
    s.description = match.description or s.description
    s.status = match.status or s.status
    # Take the provider's title when it differs (e.g. a folder named after a
    # fan translation, metadata under the official English title). Skipped if
    # another series in the library already has that name.
    new_name = (match.title or "").strip()[:512]
    if new_name and new_name != s.name:
        clash = await session.scalar(
            select(Series.id).where(Series.library_id == s.library_id, Series.name == new_name, Series.id != s.id)
        )
        if not clash:
            from trove.scanner.parsers.base import sort_title_for

            if not s.folder_path:
                # Remember the folder so rescans still find this series.
                first = (await _items(session, s.id))[:1]
                if first and first[0].files:
                    s.folder_path = str(Path(first[0].files[0].path).parent)
            s.name = new_name
            s.sort_name = sort_title_for(new_name)
    if body.provider == "mangaupdates":
        s.mangaupdates_id = match.remote_id
    if body.provider == "anilist":
        s.anilist_id = match.remote_id
    if match.cover_url:
        data = await fetch_image(match.cover_url)
        if data:
            s.cover_path = store_cover(f"series-{s.id}-{len(data)}", data, ".jpg") or s.cover_path
    for item in await _items(session, series_id):
        if item.metadata_locked:
            continue
        await service._apply_credits(item, match, replace=True)
        await service._apply_tags(item, match)
        item.metadata_source = f"{match.provider}:{match.remote_id}"[:128]
        item.metadata_fetched_at = dt.datetime.now(dt.UTC)
    await session.commit()
    return await series_detail(series_id, session, user)


class DownloadIn(BaseModel):
    item_ids: list[int] | None = None  # None = every streamed chapter


@router.post("/{series_id}/download")
async def download_chapters(series_id: int, body: DownloadIn, session: AsyncSession = Depends(get_session),
                            _: User = Depends(current_admin)) -> dict:
    """Download streamed (library-only) chapters of an extension series."""
    from trove.extensions import client
    from trove.extensions.runtime import EngineUnavailable, ensure_running
    from trove.models import SourceFollow

    items = await _items(session, series_id)
    wanted = set(body.item_ids) if body.item_ids is not None else None
    ids = []
    for it in items:
        if (it.guid or "").startswith("ext:") and (wanted is None or it.id in wanted):
            ids.append(int(it.guid.split(":", 1)[1]))
    if not ids:
        return {"queued": 0}
    try:
        await ensure_running(session)
        await client.download(ids)
    except (EngineUnavailable, client.ExtensionError) as exc:
        raise HTTPException(409, str(exc)) from exc
    follow = await session.scalar(select(SourceFollow).where(SourceFollow.series_id == series_id))
    if follow is not None:
        follow.state = "downloading"
        await session.commit()
    return {"queued": len(ids)}


class RemoveOnlineIn(BaseModel):
    item_ids: list[int] | None = None  # None = every online (not downloaded) chapter
    stop_following: bool = False


@router.post("/{series_id}/remove-online")
async def remove_online(series_id: int, body: RemoveOnlineIn, session: AsyncSession = Depends(get_session),
                        _: User = Depends(current_admin)) -> dict:
    """Remove online-only chapters (downloaded files are never touched). With
    stop_following, the source follow goes too; a series left empty is deleted."""
    from sqlalchemy import delete as sql_delete

    from trove.models import SourceFollow

    wanted = set(body.item_ids) if body.item_ids is not None else None
    items = await _items(session, series_id)
    drop = [it.id for it in items if (it.guid or "").startswith("ext:") and (wanted is None or it.id in wanted)]
    if drop:
        await session.execute(sql_delete(ReadingProgress).where(ReadingProgress.item_id.in_(drop)))
        await session.execute(sql_delete(Item).where(Item.id.in_(drop)))
    if body.stop_following:
        for row in (await session.execute(select(SourceFollow).where(SourceFollow.series_id == series_id))).scalars():
            await session.delete(row)
    await session.flush()
    left = await session.scalar(select(func.count()).select_from(Item).where(Item.series_id == series_id)) or 0
    deleted = False
    if left == 0 and body.stop_following:
        await session.execute(sql_delete(Series).where(Series.id == series_id))
        deleted = True
    await session.commit()
    return {"removed": len(drop), "left": left, "series_deleted": deleted}


_ARCHIVES = {".cbz", ".zip", ".cbr", ".cb7", ".pdf", ".epub"}
_IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
_UPLOAD_LIMIT = 2 * 1024 * 1024 * 1024


def _chapter_number_from(name: str) -> float | None:
    m = _CH.search(name) or re.search(r"(\d+(?:\.\d+)?)(?!.*\d)", Path(name).stem)
    try:
        return float(m.group(1)) if m else None
    except ValueError:
        return None


async def _series_folder(session: AsyncSession, s: Series) -> Path:
    """Where this series' files live: its known folder, the folder of one of
    its files, or a new folder named after it in the library."""
    from trove.models import Library
    from trove.sources.manga import safe_name

    if s.folder_path:
        return Path(s.folder_path)
    for it in await _items(session, s.id):
        if it.files:
            return Path(it.files[0].path).parent
    library = await session.get(Library, s.library_id)
    return Path(library.path) / safe_name(s.name)


@router.post("/{series_id}/upload")
async def upload_chapters(
    series_id: int,
    background: BackgroundTasks,
    files: Annotated[list[UploadFile], File()],
    # chapters: one file = one chapter; images: all the images = one chapter
    mode: Annotated[str, Form()] = "chapters",
    chapter: Annotated[str | None, Form()] = None,
    title: Annotated[str | None, Form()] = None,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict:
    """Add chapter files to a series. Archives keep their pages; a set of
    images becomes one CBZ. Files are named "<Series> Ch. 0012.cbz" and get a
    ComicInfo.xml, then the library is rescanned."""
    import asyncio
    import shutil
    import zipfile

    from trove.api.access import allowed_libraries, can_upload_chapters
    from trove.extensions.staging import add_comicinfo
    from trove.sources import settings as source_settings
    from trove.sources.manga import safe_name

    s = await session.get(Series, series_id)
    allowed = allowed_libraries(user)
    if s is None or (allowed is not None and s.library_id not in allowed):
        raise HTTPException(404, "Series not found")
    cfg = await source_settings.load(session)
    if not can_upload_chapters(user, s.library_id, bool(cfg.get("chapter_upload_everyone"))):
        raise HTTPException(403, "You don't have permission to upload chapters here")
    folder = await _series_folder(session, s)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(500, f"Can't write to {folder}. Mount the library read-write.") from exc

    def label(n: float) -> str:
        whole, _, frac = f"{n:g}".partition(".")
        return f"{int(whole):04d}" + (f".{frac}" if frac else "")

    def target_for(n: float | None, original: str, ext: str) -> Path:
        stem = f"{s.name} Ch. {label(n)}" if n is not None else Path(original).stem
        out = folder / (safe_name(stem) + ext)
        k = 2
        while out.exists():
            out = folder / (safe_name(f"{stem} ({k})") + ext)
            k += 1
        return out

    forced = None
    if chapter not in (None, ""):
        try:
            forced = float(chapter)
        except ValueError as exc:
            raise HTTPException(400, "Chapter number must be a number, like 12 or 12.5") from exc

    saved: list[str] = []
    if mode == "images":
        images = [f for f in files if Path(f.filename or "").suffix.lower() in _IMAGES]
        if not images:
            raise HTTPException(400, "Choose the chapter's page images (JPG, PNG, WebP…)")
        images.sort(key=lambda f: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", f.filename or "")])
        dest = target_for(forced, title or "Chapter", ".cbz")
        tmp = dest.with_suffix(".part")
        size = 0
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as zf:
            for i, f in enumerate(images, 1):
                data = await f.read()
                size += len(data)
                if size > _UPLOAD_LIMIT:
                    zf.close()
                    tmp.unlink(missing_ok=True)
                    raise HTTPException(413, "Too large (2 GB max)")
                zf.writestr(f"{i:04d}{Path(f.filename or '').suffix.lower()}", data)
        tmp.replace(dest)
        add_comicinfo(dest, s.name, {"chapterNumber": forced if forced is not None else -1, "name": title})
        saved.append(dest.name)
    else:
        for f in files:
            name = f.filename or ""
            ext = Path(name).suffix.lower()
            if ext not in _ARCHIVES:
                raise HTTPException(400, f"{name or 'That file'}: upload CBZ, CBR, CB7, ZIP, PDF or EPUB chapters, or switch to \"pages as images\"")
            n = forced if forced is not None and len(files) == 1 else _chapter_number_from(name)
            out_ext = ".cbz" if ext == ".zip" else ext
            dest = target_for(n, name, out_ext)
            tmp = dest.with_suffix(".part")
            with tmp.open("wb") as fh:
                await asyncio.to_thread(shutil.copyfileobj, f.file, fh, 1024 * 1024)
            if tmp.stat().st_size > _UPLOAD_LIMIT:
                tmp.unlink(missing_ok=True)
                raise HTTPException(413, f"{name}: too large (2 GB max)")
            tmp.replace(dest)
            if out_ext == ".cbz":
                add_comicinfo(dest, s.name, {"chapterNumber": n if n is not None else -1, "name": title if len(files) == 1 else None})
            saved.append(dest.name)
    if not s.folder_path:
        s.folder_path = str(folder)
        await session.commit()

    from trove.api.v1.libraries import run_scan

    background.add_task(run_scan, s.library_id)
    return {"saved": saved, "folder": str(folder)}


class ChapterEdit(BaseModel):
    id: int
    title: str | None = None
    kind: str | None = None  # volume | chapter | special
    volume: float | None = None
    number: float | None = None


@router.put("/{series_id}/chapters")
async def edit_chapters(series_id: int, body: list[ChapterEdit], session: AsyncSession = Depends(get_session),
                        user: User = Depends(current_admin)) -> dict:
    """Rename and renumber files in a series without touching the files.

    Edited items are locked so a rescan doesn't put the file-name guess back.
    """
    from trove.scanner.parsers.base import sort_title_for

    items = {it.id: it for it in await _items(session, series_id)}
    for edit in body:
        item = items.get(edit.id)
        if item is None:
            continue
        if edit.title is not None and edit.title.strip():
            item.title = edit.title.strip()[:1024]
            item.sort_title = sort_title_for(item.title)
        if edit.kind in ("volume", "chapter", "special"):
            item.chapter_kind = edit.kind
        item.volume_number = edit.volume
        item.series_index = edit.number
        item.metadata_locked = True
    await session.commit()
    return await series_detail(series_id, session, user)


# -- download a whole series as one ZIP (Kavita / Calibre-Web style) -------------------


class _Sink:
    """Write-only, unseekable buffer: zipfile then streams with data descriptors."""

    def __init__(self) -> None:
        self.chunks: list[bytes] = []

    def write(self, b: bytes) -> int:
        self.chunks.append(bytes(b))
        return len(b)

    def flush(self) -> None:
        pass

    def drain(self) -> bytes:
        out = b"".join(self.chunks)
        self.chunks.clear()
        return out


def _zip_stream(files: list[tuple[str, str]]):
    import zipfile

    sink = _Sink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
        for path, arcname in files:
            try:
                with open(path, "rb") as src, zf.open(arcname, "w", force_zip64=True) as dst:
                    while chunk := src.read(1 << 20):
                        dst.write(chunk)
                        yield sink.drain()
            except OSError:
                continue
            yield sink.drain()
    yield sink.drain()


@router.get("/{series_id}/zip")
async def series_zip(series_id: int, session: AsyncSession = Depends(get_session),
                     user: User = Depends(current_user_or_query_token)):
    """Every downloaded file of the series in reading order, as one ZIP."""
    from urllib.parse import quote

    from fastapi.responses import StreamingResponse

    from trove.api.access import allowed_libraries, blocked_tags, library_condition, require

    require(user, "download")
    s = await session.get(Series, series_id)
    allowed = allowed_libraries(user)
    if s is None or (allowed is not None and s.library_id not in allowed):
        raise HTTPException(404, "Series not found")
    items = await _items(session, series_id)
    if blocked_tags(user):
        ok = set((await session.execute(
            select(Item.id).where(Item.series_id == series_id, library_condition(user)))).scalars())
        items = [i for i in items if i.id in ok]
    from trove.models import MediaFile

    files: list[tuple[str, str]] = []
    seen: set[str] = set()
    for it in items:
        rows = (await session.execute(
            select(MediaFile).where(MediaFile.item_id == it.id, MediaFile.missing.is_(False)).order_by(MediaFile.sequence)
        )).scalars()
        for f in rows:
            if not Path(f.path).is_file():
                continue
            name = Path(f.path).name
            arc, n = name, 2
            while arc in seen:
                arc, n = f"{Path(name).stem} ({n}){Path(name).suffix}", n + 1
            seen.add(arc)
            files.append((f.path, arc))
    if not files:
        raise HTTPException(404, "Nothing downloaded in this series yet")
    filename = re.sub(r'[\\/:*?"<>|]+', " ", s.name).strip() or "series"
    return StreamingResponse(
        _zip_stream(files),
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}.zip"},
    )


# -- relationships ------------------------------------------------------------------------------


class SeriesLinkIn(BaseModel):
    target_id: int
    relation: str = "sequel"


@router.get("/{series_id}/links")
async def series_links(series_id: int, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)) -> list[dict]:
    from trove.api.access import allowed_libraries
    from trove.serieslinks import links_for

    if await session.get(Series, series_id) is None:
        raise HTTPException(404, "Series not found")
    return await links_for(session, series_id, allowed_libraries(user))


@router.post("/{series_id}/links", status_code=201)
async def add_series_link(series_id: int, body: SeriesLinkIn, session: AsyncSession = Depends(get_session),
                          user: User = Depends(current_admin)) -> dict:
    from trove.models import SeriesLink
    from trove.serieslinks import MANUAL

    if body.relation not in MANUAL:
        raise HTTPException(400, f"Relation must be one of: {', '.join(MANUAL)}")
    if body.target_id == series_id or await session.get(Series, series_id) is None \
            or await session.get(Series, body.target_id) is None:
        raise HTTPException(404, "Series not found")
    link = SeriesLink(series_id=series_id, target_id=body.target_id, relation=body.relation, source="manual")
    session.add(link)
    await session.commit()
    return {"id": link.id}


@router.delete("/{series_id}/links/{link_id}", status_code=204)
async def delete_series_link(series_id: int, link_id: int, session: AsyncSession = Depends(get_session),
                             user: User = Depends(current_admin)) -> None:
    from trove.models import SeriesLink

    link = await session.get(SeriesLink, link_id)
    if link is None or series_id not in (link.series_id, link.target_id):
        raise HTTPException(404, "No such link")
    await session.delete(link)
    await session.commit()


@router.post("/{series_id}/links/lookup")
async def lookup_series_links(series_id: int, session: AsyncSession = Depends(get_session),
                              user: User = Depends(current_admin)) -> dict:
    from trove.serieslinks import lookup_anilist

    s = await session.get(Series, series_id)
    if s is None:
        raise HTTPException(404, "Series not found")
    try:
        n = await lookup_anilist(session, s)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"AniList lookup failed: {e}") from e
    return {"found": n}



# -- official chapter order ---------------------------------------------------------------


class OfficialIn(BaseModel):
    url: str


@router.post("/{series_id}/official-order")
async def set_official_order(series_id: int, body: OfficialIn, session: AsyncSession = Depends(get_session),
                             user: User = Depends(current_admin)) -> dict:
    """Read the series' chapter list on WEBTOON, Tapas, Lezhin, Tappytoon, Manta
    or Mr.Blue and put the chapters (side stories included) in that order."""
    from trove import officialorder

    s = await session.get(Series, series_id)
    if s is None:
        raise HTTPException(404, "Series not found")
    from trove.sources import settings as source_settings

    cfg = await source_settings.load(session)
    cookies = {"Lezhin": cfg.get("lezhin_cookie") or "", "Mr.Blue": cfg.get("mrblue_cookie") or ""}
    url = officialorder.clean_url(body.url)
    partial_of = None
    try:
        official = await officialorder.fetch(url, cookies)
    except officialorder.PartialList as part:
        official, partial_of = part.official, part.total
    except officialorder.OrderError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't read that chapter list: {exc}") from exc
    if not official:
        raise HTTPException(404, "That chapter list is empty")
    items = await _items(session, series_id)
    local = []
    for it in items:
        c = classify(it)
        local.append({"id": it.id, "kind": c["kind"], "number": c["number"], "side": bool(c.get("side")),
                      "title": it.title})
    matched = officialorder.match(official, [e for e in local if e["kind"] != "volume"])
    for it in items:
        o = matched.get(it.id)
        it.official_order = float(o.position) if o else None
        it.official_title = (o.title[:512] or None) if o else None
    s.official_url = url[:1024]
    await session.commit()
    return {"site": officialorder.site_of(url), "official": len(official), "matched": len(matched),
            "partial_of": partial_of,
            "side_stories": sum(1 for o in official if o.side),
            "unmatched": [e["title"] for e in local if e["id"] not in matched and e["kind"] != "volume"][:50]}


@router.delete("/{series_id}/official-order", status_code=204)
async def clear_official_order(series_id: int, session: AsyncSession = Depends(get_session),
                               user: User = Depends(current_admin)) -> None:
    s = await session.get(Series, series_id)
    if s is None:
        raise HTTPException(404, "Series not found")
    for it in await _items(session, series_id):
        it.official_order = None
        it.official_title = None
    s.official_url = None
    await session.commit()



class MergeIn(BaseModel):
    other_id: int


@router.post("/{series_id}/merge")
async def merge_series(series_id: int, body: MergeIn, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_admin)) -> dict:
    """Fold another series into this one: its chapters, follows and links move
    here, and chapters this series already has as files replace their online
    stand-ins (reading progress moves over)."""
    from sqlalchemy import update

    from trove.models import ReadingProgress, SeriesLink, SourceFollow

    keep = await session.get(Series, series_id)
    other = await session.get(Series, body.other_id)
    if keep is None or other is None or keep.id == other.id:
        raise HTTPException(404, "Series not found")
    items = list((await session.execute(select(Item).where(Item.series_id == other.id))).scalars())
    mine = list((await session.execute(select(Item).where(Item.series_id == keep.id))).scalars())
    real = {float(i.series_index): i for i in mine + items
            if i.series_index is not None and not (i.guid or "").startswith("ext:")}
    moved = dropped = 0
    for it in items + [i for i in mine if (i.guid or "").startswith("ext:")]:
        if (it.guid or "").startswith("ext:") and it.series_index is not None and float(it.series_index) in real:
            target = real[float(it.series_index)]
            for p in (await session.execute(select(ReadingProgress).where(ReadingProgress.item_id == it.id))).scalars():
                has = await session.scalar(select(ReadingProgress).where(
                    ReadingProgress.item_id == target.id, ReadingProgress.user_id == p.user_id))
                if has is None:
                    p.item_id = target.id
                else:
                    await session.delete(p)
            await session.delete(it)
            dropped += 1
            continue
        if it.series_id != keep.id:
            it.series_id = keep.id
            it.library_id = keep.library_id
            moved += 1
    await session.execute(update(SourceFollow).where(SourceFollow.series_id == other.id).values(series_id=keep.id))
    await session.execute(update(SeriesLink).where(SeriesLink.series_id == other.id).values(series_id=keep.id))
    await session.execute(update(SeriesLink).where(SeriesLink.target_id == other.id).values(target_id=keep.id))
    for field in ("description", "cover_path", "mangaupdates_id", "anilist_id", "hardcover_id", "folder_path",
                  "official_url", "status", "total_volumes"):
        if not getattr(keep, field, None) and getattr(other, field, None):
            setattr(keep, field, getattr(other, field))
    await session.flush()
    from sqlalchemy import delete as sql_delete

    await session.execute(sql_delete(Series).where(Series.id == other.id))
    await session.commit()
    return {"moved": moved, "replaced_online": dropped}
