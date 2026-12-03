"""Series relationships: what to read next. Manual links, plus AniList's
relations (sequel, prequel, side story, spin-off, adaptation) for comics, matched
to series in the library where possible."""

from __future__ import annotations

import datetime as dt
import logging

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove import __version__
from trove.models import Series, SeriesLink

log = logging.getLogger(__name__)
UA = f"Trove/{__version__} (+https://github.com/slinky34/trove)"

RELATIONS = {
    "SEQUEL": "sequel", "PREQUEL": "prequel", "SIDE_STORY": "side story", "SPIN_OFF": "spin-off",
    "ALTERNATIVE": "alternative", "PARENT": "main story", "ADAPTATION": "adaptation",
    "SOURCE": "source", "SUMMARY": "summary", "COMPILATION": "compilation", "CONTAINS": "contains",
    "OTHER": "related",
}
MANUAL = ("sequel", "prequel", "side story", "spin-off", "main story", "alternative", "related")
INVERSE = {"sequel": "prequel", "prequel": "sequel", "side story": "main story", "spin-off": "main story",
           "main story": "side story", "alternative": "alternative", "related": "related"}

QUERY = """query ($id: Int) { Media(id: $id) { relations { edges { relationType node {
  id type format title { romaji english userPreferred } } } } } }"""
FIND = """query ($q: String) { Media(search: $q, type: MANGA) { id } }"""


async def _gql(query: str, variables: dict) -> dict:
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": UA}) as c:
        r = await c.post("https://graphql.anilist.co", json={"query": query, "variables": variables})
    if r.status_code == 404:
        return {}
    r.raise_for_status()
    return (r.json() or {}).get("data") or {}


async def lookup_anilist(session: AsyncSession, series: Series) -> int:
    """Replace this series' AniList links with what AniList says now. Returns count."""
    if not series.anilist_id:
        found = await _gql(FIND, {"q": series.name})
        media_id = ((found.get("Media") or {}).get("id"))
        if not media_id:
            series.links_looked_up_at = dt.datetime.now(dt.UTC)
            await session.commit()
            return 0
        series.anilist_id = str(media_id)
    data = await _gql(QUERY, {"id": int(series.anilist_id)})
    edges = (((data.get("Media") or {}).get("relations") or {}).get("edges")) or []
    known = {s.anilist_id: s.id for s in (await session.execute(
        select(Series).where(Series.anilist_id.is_not(None)))).scalars()}
    await session.execute(delete(SeriesLink).where(SeriesLink.series_id == series.id, SeriesLink.source == "anilist"))
    n = 0
    for e in edges:
        node = e.get("node") or {}
        rel = RELATIONS.get(e.get("relationType") or "", "related")
        if node.get("type") == "ANIME" and rel != "adaptation":
            continue  # anime sequels aren't reading material
        t = node.get("title") or {}
        title = t.get("english") or t.get("userPreferred") or t.get("romaji")
        aid = str(node.get("id") or "")
        target = known.get(aid)
        if target == series.id:
            continue
        label = "adaptation" if node.get("type") == "ANIME" else rel
        session.add(SeriesLink(series_id=series.id, target_id=target, relation=label, title=(title or "")[:512] or None,
                               anilist_id=aid or None, source="anilist"))
        n += 1
    series.links_looked_up_at = dt.datetime.now(dt.UTC)
    await session.commit()
    return n


async def links_for(session: AsyncSession, series_id: int, library_ids: list[int] | None) -> list[dict]:
    rows = (await session.execute(
        select(SeriesLink, Series).outerjoin(Series, Series.id == SeriesLink.target_id)
        .where(SeriesLink.series_id == series_id)
    )).all()
    # also show manual links made from the other side
    back = (await session.execute(
        select(SeriesLink, Series).join(Series, Series.id == SeriesLink.series_id)
        .where(SeriesLink.target_id == series_id, SeriesLink.source == "manual")
    )).all()
    out = []
    seen: set[int] = set()
    order = ["prequel", "main story", "sequel", "side story", "spin-off", "alternative", "adaptation", "source", "related"]
    for link, target in rows:
        if target is not None and library_ids is not None and target.library_id not in library_ids:
            target = None
        if target is not None:
            seen.add(target.id)
        out.append({"id": link.id, "relation": link.relation, "source": link.source,
                    "series_id": target.id if target else None,
                    "title": target.name if target else link.title, "anilist_id": link.anilist_id,
                    "in_library": target is not None})
    for link, other in back:
        if other.id in seen or (library_ids is not None and other.library_id not in library_ids):
            continue
        out.append({"id": link.id, "relation": INVERSE.get(link.relation, "related"), "source": "manual",
                    "series_id": other.id, "title": other.name, "anilist_id": None, "in_library": True})
    out.sort(key=lambda r: (not r["in_library"], order.index(r["relation"]) if r["relation"] in order else 99))
    return out


async def backfill(limit: int = 20) -> int:
    """Scheduled: look up AniList relations for comic series that have an AniList id
    and haven't been checked in 30 days. Gentle on AniList's 90/min limit."""
    import asyncio

    from trove.db import session_scope

    cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)
    done = 0
    async with session_scope() as session:
        ids = list((await session.execute(
            select(Series.id).where(Series.anilist_id.is_not(None),
                                    (Series.links_looked_up_at.is_(None)) | (Series.links_looked_up_at < cutoff))
            .limit(limit))).scalars())
        for sid in ids:
            s = await session.get(Series, sid)
            try:
                await lookup_anilist(session, s)
                done += 1
            except Exception:  # noqa: BLE001
                log.info("AniList relations lookup failed for series %s", sid, exc_info=True)
                s.links_looked_up_at = dt.datetime.now(dt.UTC)
                await session.commit()
            await asyncio.sleep(1.5)
    return done
