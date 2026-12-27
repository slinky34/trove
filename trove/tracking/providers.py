"""Connecting and pushing to each tracker. One `connect_*` and one `push_*` per service.

push_* get (session, integration, item) and return True when something was sent.
They raise on failure; the caller records the error on the integration.
"""

from __future__ import annotations

import html as htmllib
import json
import re
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove import __version__
from trove.models import (
    Author,
    Item,
    ItemCredit,
    ReadingProgress,
    ReadStatus,
    Series,
    UserIntegration,
)
from trove.reading import IN_PROGRESS

UA = f"Trove/{__version__} (+https://github.com/slinky34/trove)"


class TrackerError(Exception):
    pass


async def _progress(session: AsyncSession, user_id: int, item_id: int) -> ReadingProgress | None:
    return await session.scalar(
        select(ReadingProgress).where(ReadingProgress.user_id == user_id, ReadingProgress.item_id == item_id)
    )


async def _authors(session: AsyncSession, item: Item) -> list[str]:
    # Query the credits directly. session.get() returns an Item that is already
    # in the session as-is, without applying the selectinload, so touching
    # item.credits then lazy-loads inside async code (MissingGreenlet).
    rows = await session.scalars(
        select(Author.name)
        .join(ItemCredit, ItemCredit.author_id == Author.id)
        .where(ItemCredit.item_id == item.id, ItemCredit.role.in_(("author", "writer")))
        .order_by(ItemCredit.position)
    )
    return [n for n in rows if n]


async def _finished_chapter(session: AsyncSession, user_id: int, series_id: int) -> int | None:
    """Highest chapter number this user has finished in a series."""
    from trove.anilist import _chapter_number

    rows = (
        await session.execute(
            select(Item)
            .join(ReadingProgress, ReadingProgress.item_id == Item.id)
            .where(
                Item.series_id == series_id,
                ReadingProgress.user_id == user_id,
                ReadingProgress.status == ReadStatus.FINISHED,
            )
            .options(selectinload(Item.files))
        )
    ).scalars().all()
    numbers = [n for n in (_chapter_number(i) for i in rows) if n is not None]
    return int(max(numbers)) if numbers else None


# -- Hardcover -------------------------------------------------------------------------


async def connect_hardcover(fields: dict[str, str]) -> dict[str, Any]:
    from trove.metadata.base import ProviderError, ProviderUnavailable
    from trove.metadata.hardcover import HardcoverClient

    token = (fields.get("token") or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    try:
        async with HardcoverClient(token) as client:
            me = await client.me()
    except (ProviderError, ProviderUnavailable) as exc:
        raise TrackerError(f"Hardcover rejected the token: {exc}") from exc
    if not me:
        raise TrackerError("That token works but has no Hardcover account")
    return {"secret": token, "remote_id": str(me.get("id")), "username": me.get("username")}


async def push_hardcover(session: AsyncSession, integration: UserIntegration, item: Item) -> bool:
    from trove.metadata.hardcover import (
        STATUS_CURRENTLY_READING,
        STATUS_DID_NOT_FINISH,
        STATUS_PAUSED,
        STATUS_READ,
        STATUS_WANT_TO_READ,
        HardcoverClient,
    )

    progress = await _progress(session, integration.user_id, item.id)
    if progress is None or not integration.remote_user_id:
        return False
    status_id = {
        ReadStatus.READING: STATUS_CURRENTLY_READING,
        ReadStatus.REREADING: STATUS_CURRENTLY_READING,
        ReadStatus.ON_HOLD: STATUS_PAUSED,
        ReadStatus.SKIMMED: STATUS_READ,
        ReadStatus.FINISHED: STATUS_READ,
        ReadStatus.ABANDONED: STATUS_DID_NOT_FINISH,
        ReadStatus.WANT_TO_READ: STATUS_WANT_TO_READ,
    }.get(progress.status)
    if status_id is None:
        return False
    async with HardcoverClient(integration.access_token) as client:
        if not item.hardcover_id:
            # Not matched yet: by ISBN, else a confident title + author search.
            match = await client.get_by_isbn(item.isbn13) if item.isbn13 else None
            if match is None:
                authors = await _authors(session, item)
                hits = await client.search(item.title, authors[0] if authors else None, limit=3)
                match = hits[0] if hits and hits[0].confidence >= 0.85 else None
            if match is None:
                return False
            item.hardcover_id = match.remote_id
        return await client.set_reading_status(
            int(integration.remote_user_id), int(item.hardcover_id), status_id
        )


# -- AniList ---------------------------------------------------------------------------


async def connect_anilist(fields: dict[str, str]) -> dict[str, Any]:
    from trove import anilist

    token = (fields.get("token") or "").strip()
    try:
        who = await anilist.viewer(token)
    except anilist.AniListError as exc:
        raise TrackerError(str(exc)) from exc
    return {"secret": token, "remote_id": str(who["id"]), "username": who.get("name")}


async def push_anilist(session: AsyncSession, integration: UserIntegration, item: Item) -> bool:
    from trove import anilist

    progress = await _progress(session, integration.user_id, item.id)
    if progress is None or progress.status != ReadStatus.FINISHED or not item.series_id:
        return False
    integration.last_error = None
    sent = await anilist.push_progress(session, integration.user_id, item)
    if sent is None and integration.last_error:
        raise TrackerError(integration.last_error)
    return sent is not None


# -- MangaUpdates ----------------------------------------------------------------------

MU_READING, MU_COMPLETE = 0, 2


def _mu_base() -> str:
    from trove.config import get_settings

    return get_settings().mangaupdates_api_url.rstrip("/")


async def connect_mangaupdates(fields: dict[str, str]) -> dict[str, Any]:
    username, password = (fields.get("username") or "").strip(), fields.get("password") or ""
    if not username or not password:
        raise TrackerError("MangaUpdates needs your username and password")
    async with httpx.AsyncClient(timeout=20, headers={"user-agent": UA}) as client:
        r = await client.put(f"{_mu_base()}/account/login", json={"username": username, "password": password})
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    ctx = body.get("context") or {}
    if r.status_code != 200 or not ctx.get("session_token"):
        raise TrackerError(body.get("reason") or f"MangaUpdates said {r.status_code}")
    return {"secret": ctx["session_token"], "remote_id": str(ctx.get("uid") or ""), "username": username}


async def push_mangaupdates(session: AsyncSession, integration: UserIntegration, item: Item) -> bool:
    if not item.series_id:
        return False
    series = await session.get(Series, item.series_id)
    if series is None:
        return False
    chapter = await _finished_chapter(session, integration.user_id, series.id)
    if chapter is None:
        return False
    if not (series.mangaupdates_id and str(series.mangaupdates_id).isdigit()):
        from trove.metadata.mangaupdates import MangaUpdatesClient

        async with MangaUpdatesClient() as mu:
            hits = await mu.search(series.name, limit=3)
        if not hits or hits[0].confidence < 0.85:
            return False
        series.mangaupdates_id = str(hits[0].remote_id)
    sid = int(series.mangaupdates_id)
    headers = {"user-agent": UA, "Authorization": f"Bearer {integration.access_token}"}
    async with httpx.AsyncClient(timeout=20, headers=headers) as client:
        r = await client.get(f"{_mu_base()}/lists/series/{sid}")
        if r.status_code == 401:
            raise TrackerError("MangaUpdates signed Trove out; reconnect it in Settings → Account → Tracking")
        if r.status_code == 404:
            r = await client.post(f"{_mu_base()}/lists/series",
                                  json=[{"series": {"id": sid}, "list_id": MU_READING, "status": {"chapter": chapter}}])
        else:
            current = r.json() if r.status_code == 200 else {}
            remote = int(((current.get("status") or {}).get("chapter")) or 0)
            if chapter <= remote:
                return False
            r = await client.post(f"{_mu_base()}/lists/series/update",
                                  json=[{"series": {"id": sid}, "list_id": current.get("list_id", MU_READING),
                                         "status": {"chapter": chapter}}])
    if r.status_code == 412:
        raise TrackerError("MangaUpdates asks for 5 seconds between updates; it will be sent next time")
    if r.status_code >= 400:
        raise TrackerError(f"MangaUpdates said {r.status_code}")
    return True


# -- The StoryGraph ----------------------------------------------------------------------
# No public API: Trove uses the website with the user's own sign-in cookie, the same
# requests the site makes when you change a book's status on it.

SG = "https://app.thestorygraph.com"
SG_STATUS = {
    ReadStatus.WANT_TO_READ: "to-read",
    ReadStatus.READING: "currently-reading",
    ReadStatus.REREADING: "currently-reading",
    ReadStatus.ON_HOLD: "currently-reading",
    ReadStatus.FINISHED: "read",
    ReadStatus.SKIMMED: "read",
    ReadStatus.ABANDONED: "did-not-finish",
}


class _StoryGraph:
    def __init__(self, integration: UserIntegration | None, cookies: dict[str, str]) -> None:
        self.integration = integration
        self.cookies = cookies

    def _client(self) -> httpx.AsyncClient:
        jar = {"remember_user_token": self.cookies.get("remember", "")}
        if self.cookies.get("session"):
            jar["_storygraph_session"] = self.cookies["session"]
        return httpx.AsyncClient(timeout=30, follow_redirects=True, cookies=jar,
                                 headers={"user-agent": UA, "accept": "text/html"})

    def _keep_session(self, r: httpx.Response) -> None:
        new = r.cookies.get("_storygraph_session")
        if new and self.integration is not None:
            self.cookies["session"] = new
            self.integration.access_token = json.dumps(self.cookies)

    async def get(self, path: str) -> str:
        async with self._client() as c:
            r = await c.get(SG + path)
        self._keep_session(r)
        if "/users/sign_in" in str(r.url):
            raise TrackerError("StoryGraph signed Trove out; paste a fresh cookie in Settings → Account → Tracking")
        if r.status_code != 200:
            raise TrackerError(f"StoryGraph said {r.status_code}")
        return r.text

    async def post(self, path: str, form: dict[str, str], csrf: str) -> None:
        async with self._client() as c:
            r = await c.post(SG + path, data={**form, "authenticity_token": csrf},
                             headers={"X-CSRF-Token": csrf})
        self._keep_session(r)
        if "/users/sign_in" in str(r.url):
            raise TrackerError("StoryGraph signed Trove out; paste a fresh cookie in Settings → Account → Tracking")
        if r.status_code >= 400:
            raise TrackerError(f"StoryGraph said {r.status_code}")


def _csrf(page: str) -> str:
    m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
    if not m:
        raise TrackerError("StoryGraph's page has changed; Trove can't update it right now")
    return htmllib.unescape(m.group(1))


def _first_book(page: str) -> str | None:
    block = page.split("book-title-author-and-series", 1)
    if len(block) < 2:
        return None
    m = re.search(r'href="/books/([^/?"]+)', block[1])
    return m.group(1) if m else None


async def connect_storygraph(fields: dict[str, str]) -> dict[str, Any]:
    token = (fields.get("remember_token") or "").strip()
    if token.startswith("remember_user_token="):
        token = token.split("=", 1)[1]
    if not token:
        raise TrackerError("Paste the remember_user_token cookie from app.thestorygraph.com")
    sg = _StoryGraph(None, {"remember": token})
    page = await sg.get("/")
    m = re.search(r'href="/profile/([^"/?]+)"', page)
    return {"secret": json.dumps(sg.cookies), "remote_id": m.group(1) if m else "", "username": m.group(1) if m else None}


async def push_storygraph(session: AsyncSession, integration: UserIntegration, item: Item) -> bool:
    progress = await _progress(session, integration.user_id, item.id)
    status = SG_STATUS.get(progress.status) if progress else None
    if status is None:
        return False
    try:
        cookies = json.loads(integration.access_token)
    except (TypeError, json.JSONDecodeError):
        cookies = {"remember": integration.access_token}
    sg = _StoryGraph(integration, cookies)
    book_id = item.storygraph_id
    if not book_id:
        authors = await _authors(session, item)
        terms = [item.isbn13] if item.isbn13 else []
        terms.append(f"{item.title} {authors[0] if authors else ''}".strip())
        for term in terms:
            book_id = _first_book(await sg.get(f"/browse?search_term={quote(term)}"))
            if book_id:
                break
        if not book_id:
            return False
        item.storygraph_id = book_id
    page = await sg.get(f"/books/{book_id}")
    csrf = _csrf(page)
    await sg.post(f"/update-status.js?book_id={book_id}&status={status}", {}, csrf)
    if progress.status in IN_PROGRESS and progress.percent:
        pages = re.search(r'name="read_status\[book_num_of_pages\]"[^>]*value="(\d+)"', page)
        await sg.post("/update-progress", {
            "read_status[progress_number]": str(round(progress.percent)),
            "read_status[progress_type]": "percentage",
            "read_status[book_num_of_pages]": pages.group(1) if pages else "0",
            "book_id": book_id,
            "on_book_page": "true",
        }, csrf)
    return True


async def _connect_readwise(fields: dict[str, str]) -> dict[str, Any]:
    from trove.highlights import connect_readwise

    return await connect_readwise(fields)


async def _push_none(session: AsyncSession, integration: UserIntegration, item: Item) -> bool:
    return False  # Readwise gets highlights, not reading progress


CONNECT = {
    "readwise": _connect_readwise,
    "hardcover": connect_hardcover,
    "storygraph": connect_storygraph,
    "anilist": connect_anilist,
    "mangaupdates": connect_mangaupdates,
}
PUSH = {
    "readwise": _push_none,
    "hardcover": push_hardcover,
    "storygraph": push_storygraph,
    "anilist": push_anilist,
    "mangaupdates": push_mangaupdates,
}
