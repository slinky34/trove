"""Photos and biographies for the people in the library (Audiobookshelf-style author pages).

Who to ask depends on what the person does in the library:

* audiobook authors and narrators: Audnexus (Audible's author pages),
* comic and manga writers and artists: AniList staff,
* everyone: Wikipedia (only when the article describes a writer, artist,
  narrator…, so a namesake footballer isn't used), then Open Library.

Only missing fields are filled; a photo or bio set by hand stays. A background
job works through people without a photo or bio a few at a time.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from urllib.parse import quote

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove import __version__
from trove.covers import store_cover
from trove.models import Author, Item, ItemCredit, MediaType

log = logging.getLogger(__name__)
UA = f"Trove/{__version__} (+https://github.com/slinky34/trove)"
RETRY_AFTER = dt.timedelta(days=14)
PER_RUN = 15
_PROFESSION = re.compile(
    r"\b(author|writer|novelist|poet|journalist|narrator|voice|actor|actress|illustrator|artist|"
    r"cartoonist|mangaka|manga|comic|screenwriter|playwright|historian|biographer|essayist|editor|"
    r"translator|scientist|philosopher|columnist|broadcaster|comedian|podcaster)\b",
    re.I,
)


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


async def _kinds(session: AsyncSession, author_id: int) -> set[MediaType]:
    rows = await session.execute(
        select(Item.media_type).join(ItemCredit, ItemCredit.item_id == Item.id)
        .where(ItemCredit.author_id == author_id).distinct()
    )
    return set(rows.scalars())


async def _audnexus(c: httpx.AsyncClient, name: str) -> dict | None:
    r = await c.get("https://api.audnex.us/authors", params={"name": name})
    if r.status_code != 200:
        return None
    hit = next((a for a in r.json() or [] if _norm(a.get("name", "")) == _norm(name)), None)
    if not hit:
        return None
    d = await c.get(f"https://api.audnex.us/authors/{hit['asin']}")
    if d.status_code != 200:
        return None
    body = d.json()
    return {"bio": body.get("description"), "image": body.get("image"), "source": "Audible (Audnexus)"}


async def _anilist(c: httpx.AsyncClient, name: str) -> dict | None:
    q = "query ($s: String) { Staff(search: $s) { name { full native } image { large } description(asHtml: false) } }"
    r = await c.post("https://graphql.anilist.co", json={"query": q, "variables": {"s": name}})
    staff = ((r.json() or {}).get("data") or {}).get("Staff") if r.status_code == 200 else None
    if not staff or _norm((staff.get("name") or {}).get("full") or "") != _norm(name):
        return None
    image = (staff.get("image") or {}).get("large")
    if image and "default" in image:
        image = None
    bio = re.sub(r"__|~!|!~|\[(.*?)\]\(.*?\)", r"\1", staff.get("description") or "").strip()
    # Many staff pages hold only links ("Twitter"), which isn't a biography.
    bio = bio if len(bio) >= 60 else None
    return {"bio": bio, "image": image, "source": "AniList"}


async def _wikipedia(c: httpx.AsyncClient, name: str) -> dict | None:
    r = await c.get(f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(name.replace(' ', '_'))}")
    if r.status_code != 200:
        return None
    d = r.json()
    if d.get("type") != "standard" or not _PROFESSION.search(d.get("description") or ""):
        return None
    if _norm(d.get("title", "")) != _norm(name):
        return None
    return {
        "bio": d.get("extract"),
        "image": (d.get("originalimage") or d.get("thumbnail") or {}).get("source"),
        "source": "Wikipedia",
    }


async def _openlibrary(c: httpx.AsyncClient, name: str) -> dict | None:
    r = await c.get("https://openlibrary.org/search/authors.json", params={"q": name, "limit": 1})
    docs = (r.json() or {}).get("docs") or [] if r.status_code == 200 else []
    if not docs or _norm(docs[0].get("name", "")) != _norm(name):
        return None
    detail = (await c.get(f"https://openlibrary.org/authors/{docs[0]['key']}.json")).json()
    bio = detail.get("bio")
    if isinstance(bio, dict):
        bio = bio.get("value")
    photos = [p for p in detail.get("photos") or [] if isinstance(p, int) and p > 0]
    image = f"https://covers.openlibrary.org/a/id/{photos[0]}-L.jpg" if photos else None
    return {"bio": bio, "image": image, "source": "Open Library"}


async def enrich_person(session: AsyncSession, author: Author, force: bool = False) -> list[str]:
    """Fill this person's missing photo and biography. Returns the sources used."""
    kinds = await _kinds(session, author.id)
    order = []
    if MediaType.AUDIOBOOK in kinds:
        order.append(_audnexus)
    if MediaType.COMIC in kinds:
        order.append(_anilist)
    order += [_wikipedia, _openlibrary]
    used: list[str] = []
    got_bio = got_image = False
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": UA}, follow_redirects=True) as c:
        for source in order:
            # By hand ("Get bio & photo") the first source to have one replaces it;
            # otherwise only what's missing is filled.
            want_bio = not got_bio and (force or not author.biography)
            want_image = not got_image and (force or not author.image_path)
            if not (want_bio or want_image):
                break
            try:
                found = await source(c, author.name)
            except (httpx.HTTPError, ValueError) as exc:
                log.info("%s lookup for %s failed: %s", source.__name__, author.name, exc)
                continue
            if not found:
                continue
            took = False
            if want_bio and found.get("bio"):
                author.biography = str(found["bio"])[:8000]
                got_bio = took = True
            if want_image and found.get("image"):
                try:
                    img = await c.get(found["image"])
                    if img.status_code == 200 and len(img.content) > 1000:
                        path = store_cover(f"author-{author.id}-{len(img.content)}", img.content, ".jpg")
                        if path:
                            author.image_path = path
                            got_image = took = True
                except httpx.HTTPError:
                    pass
            if took:
                used.append(found["source"])
    author.looked_up_at = dt.datetime.now(dt.UTC)
    return used


async def enrich_missing(limit: int = PER_RUN) -> int:
    """Scheduled: people without a photo or bio, not tried in the last two weeks."""
    from trove.db import session_scope

    done = 0
    cutoff = dt.datetime.now(dt.UTC) - RETRY_AFTER
    async with session_scope() as session:
        rows = await session.execute(
            select(Author)
            .where(
                or_(Author.image_path.is_(None), Author.biography.is_(None)),
                or_(Author.looked_up_at.is_(None), Author.looked_up_at < cutoff),
            )
            .order_by(Author.id)
            .limit(limit)
        )
        for author in rows.scalars():
            try:
                if await enrich_person(session, author):
                    done += 1
            except Exception as exc:  # noqa: BLE001 - one person never stops the rest
                log.info("people lookup for %s failed: %s", author.name, exc)
                author.looked_up_at = dt.datetime.now(dt.UTC)
            await session.commit()
    if done:
        log.info("found photos or bios for %d people", done)
    return done


async def lookup_many(author_ids: list[int]) -> int:
    """Look these people up again now (photo and biography), one at a time so
    the sources aren't flooded. Runs in the background; shown in Activity."""
    import asyncio

    from trove import activity
    from trove.db import session_scope

    found = 0
    with activity.task("metadata", "Looking up people", f"{len(author_ids)} people") as t:
        async with session_scope() as session:
            for n, aid in enumerate(author_ids, 1):
                t["progress"] = (n, len(author_ids))
                author = await session.get(Author, aid)
                if author is None:
                    continue
                try:
                    if await enrich_person(session, author, force=True):
                        found += 1
                except Exception as exc:  # noqa: BLE001 - one person never stops the rest
                    log.info("people lookup for %s failed: %s", author.name, exc)
                    author.looked_up_at = dt.datetime.now(dt.UTC)
                await session.commit()
                await asyncio.sleep(0.5)
    log.info("bulk people lookup: found photos or bios for %d of %d", found, len(author_ids))
    return found
