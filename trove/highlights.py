"""Highlights from every reader in one place (web, KOReader, Kobo), exports, and
sending new ones to Readwise."""

from __future__ import annotations

import csv
import io
import json
import logging
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove import __version__
from trove.models import Bookmark, Item, ItemCredit, UserIntegration

log = logging.getLogger(__name__)
UA = f"Trove/{__version__} (+https://github.com/slinky34/trove)"


def source_of(b: Bookmark) -> str:
    color = (b.color or "").lower()
    if color.startswith("koreader"):
        return "koreader"
    if color.startswith("kobo"):
        return "kobo"
    return "web"


def color_of(b: Bookmark) -> str:
    color = (b.color or "").lower()
    for c in ("yellow", "green", "blue", "pink", "purple", "orange", "red", "gray"):
        if c in color:
            return c
    return "yellow"


async def list_highlights(session: AsyncSession, user_id: int, *, item_id: int | None = None,
                          q: str | None = None, source: str | None = None, color: str | None = None,
                          without_libraries: list[int] | None = None) -> list[dict]:
    stmt = (
        select(Bookmark, Item)
        .join(Item, Item.id == Bookmark.item_id)
        .where(Bookmark.user_id == user_id, Bookmark.highlight_text.is_not(None))
        .options(selectinload(Item.credits).selectinload(ItemCredit.author))
        .order_by(Bookmark.created_at.desc())
    )
    if item_id:
        stmt = stmt.where(Bookmark.item_id == item_id)
    if without_libraries:
        stmt = stmt.where(Item.library_id.not_in(without_libraries))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where((Bookmark.highlight_text.ilike(like)) | (Bookmark.note.ilike(like)) | (Item.title.ilike(like)))
    out = []
    for b, item in (await session.execute(stmt)).all():
        row = {
            "id": b.id, "item_id": item.id, "book": item.title,
            "authors": [a.name for a in item.authors], "text": b.highlight_text, "note": b.note,
            "chapter": b.title, "locator": b.locator, "percent": b.percent,
            "source": source_of(b), "color": color_of(b), "created_at": b.created_at,
        }
        if source and row["source"] != source:
            continue
        if color and row["color"] != color:
            continue
        out.append(row)
    return out


def export(rows: list[dict], fmt: str) -> tuple[str, str]:
    """(body, media type) as Markdown (grouped by book), CSV or JSON."""
    if fmt == "json":
        return json.dumps(rows, default=str, indent=2), "application/json"
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["book", "authors", "chapter", "highlight", "note", "color", "source", "created"])
        for r in rows:
            w.writerow([r["book"], "; ".join(r["authors"]), r["chapter"] or "", r["text"], r["note"] or "",
                        r["color"], r["source"], r["created_at"]])
        return buf.getvalue(), "text/csv"
    lines: list[str] = []
    book = None
    for r in sorted(rows, key=lambda r: (r["book"].lower(), r["percent"] or 0)):
        if r["book"] != book:
            book = r["book"]
            lines += ["", f"## {book}" + (f" — {', '.join(r['authors'])}" if r["authors"] else ""), ""]
        quote = "\n".join(f"> {line}" for line in (r["text"] or "").splitlines() or [""])
        lines.append(quote)
        if r["note"]:
            lines.append(f"\n{r['note']}")
        if r["chapter"]:
            lines.append(f"\n— {r['chapter']}")
        lines.append("")
    return "# Highlights\n" + "\n".join(lines), "text/markdown"


# -- Readwise -------------------------------------------------------------------------------


async def connect_readwise(fields: dict[str, str]) -> dict[str, Any]:
    from trove.tracking.providers import TrackerError

    token = (fields.get("token") or "").strip()
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": UA, "Authorization": f"Token {token}"}) as c:
        r = await c.get("https://readwise.io/api/v2/auth/")
    if r.status_code != 204:
        raise TrackerError("Readwise didn't accept that token (readwise.io/access_token)")
    return {"secret": token, "remote_id": "", "username": "Readwise"}


async def push_readwise(session: AsyncSession, user_id: int, bookmark_ids: list[int]) -> int:
    """Send these highlights to the user's Readwise, if connected with sync on."""
    integration = await session.scalar(select(UserIntegration).where(
        UserIntegration.user_id == user_id, UserIntegration.provider == "readwise",
        UserIntegration.enabled.is_(True), UserIntegration.sync_progress.is_(True)))
    if integration is None or not bookmark_ids:
        return 0
    rows = (await session.execute(
        select(Bookmark, Item).join(Item, Item.id == Bookmark.item_id)
        .where(Bookmark.id.in_(bookmark_ids), Bookmark.highlight_text.is_not(None))
        .options(selectinload(Item.credits).selectinload(ItemCredit.author))
    )).all()
    from trove.tracking import excluded, library_ids

    only = library_ids(integration)
    keep = []
    for b, item in rows:
        if only is not None and item.library_id not in only:
            continue
        if await excluded(session, user_id, item):
            continue
        keep.append((b, item))
    rows = keep
    payload = [{
        "text": b.highlight_text[:8191],
        "title": item.title,
        "author": ", ".join(a.name for a in item.authors) or None,
        "source_type": "trove",
        "category": "books",
        "note": b.note,
        "location_type": "order",
        "highlighted_at": b.created_at.isoformat() if b.created_at else None,
    } for b, item in rows]
    if not payload:
        return 0
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": UA,
                                                       "Authorization": f"Token {integration.access_token}"}) as c:
        r = await c.post("https://readwise.io/api/v2/highlights/", json={"highlights": payload})
    from trove.tracking import mark

    if r.status_code >= 300:
        mark(integration, f"Readwise said {r.status_code}")
        await session.commit()
        return 0
    mark(integration, None)
    await session.commit()
    return len(payload)


async def push_readwise_background(user_id: int, bookmark_ids: list[int]) -> None:
    from trove.db import session_scope

    try:
        async with session_scope() as session:
            await push_readwise(session, user_id, bookmark_ids)
    except Exception:  # noqa: BLE001
        log.warning("Readwise push failed", exc_info=True)
