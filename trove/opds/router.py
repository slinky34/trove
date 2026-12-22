"""OPDS 1.2 catalog, for KOReader and any other OPDS reader app.

KOReader: File browser → ⋯ → OPDS catalog → + → URL `<TROVE_EXTERNAL_URL>/opds`,
with your Trove username and password (HTTP Basic auth).

Only books and comics are listed: OPDS clients cannot play audio.
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove.config import get_settings
from trove.covers import cover_path
from trove.db import get_session
from trove.models import Author, Item, ItemCredit, Library, MediaType, Series, User
from trove.security import verify_password

router = APIRouter(prefix="/opds", tags=["opds"], include_in_schema=False)

NAV = "application/atom+xml;profile=opds-catalog;kind=navigation"
ACQ = "application/atom+xml;profile=opds-catalog;kind=acquisition"
PAGE = 50
READABLE = (MediaType.BOOK, MediaType.COMIC)
MIME = {
    "epub": "application/epub+zip",
    "kepub": "application/kepub+zip",
    "pdf": "application/pdf",
    "cbz": "application/vnd.comicbook+zip",
    "cbr": "application/vnd.comicbook-rar",
    "cb7": "application/x-cb7",
    "mobi": "application/x-mobipocket-ebook",
    "azw3": "application/vnd.amazon.ebook",
}

# Basic auth means argon2 on every request; KOReader fires several per page.
# Remember a successful (user, password) briefly to keep browsing snappy.
_auth_cache: dict[str, tuple[int, float, str]] = {}
_AUTH_TTL = 300.0


def _challenge() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Authentication required",
        headers={"WWW-Authenticate": 'Basic realm="Trove OPDS"'},
    )


async def opds_user(request: Request, session: AsyncSession = Depends(get_session)) -> User:
    user = await _opds_user(request, session)
    from trove.api.access import bind_viewer, permissions

    if not permissions(user).get("opds"):
        raise HTTPException(403, "OPDS access is turned off for this account")
    return await bind_viewer(session, user)


async def _opds_user(request: Request, session: AsyncSession) -> User:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("basic "):
        raise _challenge()
    try:
        username, _, password = base64.b64decode(header[6:]).decode("utf-8").partition(":")
    except (binascii.Error, UnicodeDecodeError):
        raise _challenge() from None
    from trove import ratelimit

    now = dt.datetime.now().timestamp()
    cached = _auth_cache.get(header)
    if cached and now - cached[1] < _AUTH_TTL:
        user = await session.get(User, cached[0])
        # The cache is only valid for the password it was made with.
        if user is not None and user.is_active and user.password_hash == cached[2]:
            return user
    keys = (ratelimit.client_ip(request), f"user:{username.lower()}")
    ratelimit.check(*keys)
    from trove import apikeys

    if apikeys.is_key(password):
        # An API key in place of the password: any username works, the key
        # decides whose library this is.
        user = await apikeys.user_for(session, password)
        if user is None:
            ratelimit.failed(*keys)
            raise _challenge()
        ratelimit.succeeded(*keys)
        return user
    user = await session.scalar(select(User).where(func.lower(User.username) == username.lower()))
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        _auth_cache.pop(header, None)
        ratelimit.failed(*keys)
        raise _challenge()
    if user.must_change_password:  # a password someone else set: signing in to Trove comes first
        raise _challenge()
    ratelimit.succeeded(*keys)
    _auth_cache[header] = (user.id, now, user.password_hash)
    return user


def _base() -> str:
    return get_settings().external_url.rstrip("/")


def _feed(
    fid: str, title: str, entries: list[str], kind: str, links: list[str] | None = None
) -> Response:
    now = dt.datetime.now(dt.UTC).isoformat()
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opds="http://opds-spec.org/2010/catalog" '
        'xmlns:dc="http://purl.org/dc/terms/" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">'
        f"<id>urn:trove:{escape(fid)}</id><title>{escape(title)}</title><updated>{now}</updated>"
        "<author><name>Trove</name></author>"
        f'<link rel="start" href="{_base()}/opds" type="{NAV}"/>'
        f'<link rel="search" href="{_base()}/opds/opensearch.xml" type="application/opensearchdescription+xml"/>'
        + "".join(links or [])
        + "".join(entries)
        + "</feed>"
    )
    return Response(body, media_type=kind)


def _nav_entry(eid: str, title: str, href: str, content: str = "", kind: str = ACQ) -> str:
    now = dt.datetime.now(dt.UTC).isoformat()
    return (
        f"<entry><id>urn:trove:{escape(eid)}</id><title>{escape(title)}</title><updated>{now}</updated>"
        f'<content type="text">{escape(content)}</content>'
        f'<link rel="subsection" href={quoteattr(href)} type="{kind}"/></entry>'
    )


def _item_entry(item: Item) -> str:
    authors = "".join(
        f"<author><name>{escape(c.author.name)}</name></author>"
        for c in item.credits
        if c.role in ("author", "writer")
    )
    links = []
    if item.cover_path:
        cover = f"{_base()}/opds/cover/{item.id}"
        links.append(f'<link rel="http://opds-spec.org/image" href="{cover}" type="image/jpeg"/>')
        links.append(
            f'<link rel="http://opds-spec.org/image/thumbnail" href="{cover}" type="image/jpeg"/>'
        )
    seen = set()
    for f in item.files:
        if f.missing or f.fmt in seen:
            continue
        seen.add(f.fmt)
        links.append(
            f'<link rel="http://opds-spec.org/acquisition" href="{_base()}/opds/download/{item.id}/{f.fmt}" '
            f'type="{MIME.get(f.fmt, "application/octet-stream")}" length="{f.size_bytes}"/>'
        )
    summary = escape((item.description or "")[:2000])
    series = ""
    if item.series is not None:
        idx = f" #{item.series_index:g}" if item.series_index is not None else ""
        series = f"<dc:isPartOf>{escape(item.series.name + idx)}</dc:isPartOf>"
    updated = (item.updated_at or item.added_at).isoformat()
    lang = f"<dc:language>{escape(item.language)}</dc:language>" if item.language else ""
    return (
        f"<entry><id>urn:uuid:{item.uuid}</id><title>{escape(item.title)}</title>{authors}"
        f"<updated>{updated}</updated>{lang}{series}<summary>{summary}</summary>{''.join(links)}</entry>"
    )


_LOAD = (
    selectinload(Item.credits).selectinload(ItemCredit.author),
    selectinload(Item.files),
    selectinload(Item.series),
)


def _paging(href: str, offset: int, total: int) -> list[str]:
    sep = "&amp;" if "?" in href else "?"
    links = []
    if offset + PAGE < total:
        links.append(f'<link rel="next" href="{href}{sep}offset={offset + PAGE}" type="{ACQ}"/>')
    if offset > 0:
        links.append(
            f'<link rel="previous" href="{href}{sep}offset={max(0, offset - PAGE)}" type="{ACQ}"/>'
        )
    return links


async def _items_feed(
    session: AsyncSession, fid: str, title: str, href: str, stmt, offset: int
) -> Response:
    total = (
        await session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    )
    rows = await session.execute(stmt.options(*_LOAD).offset(offset).limit(PAGE))
    entries = [_item_entry(i) for i in rows.scalars().unique()]
    return _feed(fid, title, entries, ACQ, _paging(href, offset, total))


@router.get("")
async def root(
    session: AsyncSession = Depends(get_session), user: User = Depends(opds_user)
) -> Response:
    b = _base()
    entries = [
        _nav_entry("recent", "Recently added", f"{b}/opds/recent", "Newest first"),
        _nav_entry("series", "Series", f"{b}/opds/series", "Browse by series", NAV),
    ]
    libs = await session.execute(
        select(Library)
        .where(Library.enabled.is_(True), Library.media_type.in_(READABLE))
        .order_by(Library.name)
    )
    for lib in libs.scalars():
        entries.append(
            _nav_entry(
                f"lib-{lib.id}", lib.name, f"{b}/opds/library/{lib.id}", lib.media_type.value
            )
        )
    return _feed("root", "Trove", entries, NAV)


@router.get("/opensearch.xml")
async def opensearch() -> Response:
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">'
        "<ShortName>Trove</ShortName><Description>Search Trove</Description>"
        f'<Url type="{ACQ}" template="{_base()}/opds/search?q={{searchTerms}}"/>'
        "</OpenSearchDescription>"
    )
    return Response(body, media_type="application/opensearchdescription+xml")


def _limit(user: User) -> list:
    from trove.api.access import library_condition

    cond = library_condition(user)
    return [] if cond is None else [cond]


def _readable(user: User | None = None):
    stmt = select(Item).where(Item.media_type.in_(READABLE))
    if user is not None:
        from trove.api.access import library_condition

        if (cond := library_condition(user)) is not None:
            stmt = stmt.where(cond)
    return stmt


@router.get("/recent")
async def recent(
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(opds_user),
) -> Response:
    stmt = _readable(user).order_by(Item.added_at.desc())
    return await _items_feed(
        session, "recent", "Recently added", f"{_base()}/opds/recent", stmt, offset
    )


@router.get("/library/{library_id}")
async def library(
    library_id: int,
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(opds_user),
) -> Response:
    lib = await session.get(Library, library_id)
    if lib is None:
        raise HTTPException(404)
    stmt = _readable(user).where(Item.library_id == library_id).order_by(Item.sort_title)
    return await _items_feed(
        session, f"lib-{lib.id}", lib.name, f"{_base()}/opds/library/{lib.id}", stmt, offset
    )


@router.get("/series")
async def series_list(
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(opds_user),
) -> Response:
    b = _base()
    rows = await session.execute(
        select(Series, func.count(Item.id))
        .join(Item, Item.series_id == Series.id)
        .where(Item.media_type.in_(READABLE), *_limit(user))
        .group_by(Series.id)
        .order_by(Series.sort_name)
        .offset(offset)
        .limit(PAGE)
    )
    entries = [
        _nav_entry(f"series-{s.id}", s.name, f"{b}/opds/series/{s.id}", f"{n} items")
        for s, n in rows.all()
    ]
    total = (
        await session.scalar(
            select(func.count(func.distinct(Item.series_id))).where(Item.media_type.in_(READABLE), *_limit(user))
        )
        or 0
    )
    return _feed("series", "Series", entries, NAV, _paging(f"{b}/opds/series", offset, total))


@router.get("/series/{series_id}")
async def series_items(
    series_id: int,
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(opds_user),
) -> Response:
    s = await session.get(Series, series_id)
    if s is None:
        raise HTTPException(404)
    stmt = (
        _readable(user).where(Item.series_id == series_id).order_by(Item.series_index, Item.sort_title)
    )
    return await _items_feed(
        session, f"series-{s.id}", s.name, f"{_base()}/opds/series/{s.id}", stmt, offset
    )


@router.get("/search")
async def search(
    q: str = Query("", max_length=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(opds_user),
) -> Response:
    like = f"%{q.strip()}%"
    stmt = (
        _readable(user)
        .outerjoin(ItemCredit, ItemCredit.item_id == Item.id)
        .outerjoin(Author, Author.id == ItemCredit.author_id)
        .where(or_(Item.title.ilike(like), Author.name.ilike(like)))
        .distinct()
        .order_by(Item.sort_title)
    )
    from urllib.parse import quote

    href = f"{_base()}/opds/search?q={quote(q)}"
    return await _items_feed(session, "search", f"Search: {q}", href, stmt, offset)


@router.get("/cover/{item_id}")
async def cover(
    item_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(opds_user)
) -> Response:
    item = await session.get(Item, item_id)
    if item is not None:
        from trove.api.access import check_item_async

        await check_item_async(session, user, item)
    path = cover_path(item.cover_path) if item else None
    if path is None:
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg")


@router.get("/download/{item_id}/{fmt}")
async def download(
    item_id: int,
    fmt: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(opds_user),
) -> Response:
    item = await session.get(Item, item_id, options=[selectinload(Item.files)])
    if item is None or item.media_type not in READABLE:
        raise HTTPException(404)
    from trove.api.access import check_item_async, require

    await check_item_async(session, user, item)
    require(user, "download")
    f = next((f for f in item.files if f.fmt == fmt and not f.missing), None)
    if f is None or not Path(f.path).is_file():
        raise HTTPException(404)
    # Keep the on-disk filename: KOReader's kosync "filename" hash mode and its
    # history both key off it.
    return FileResponse(
        f.path, media_type=MIME.get(fmt, "application/octet-stream"), filename=Path(f.path).name
    )
