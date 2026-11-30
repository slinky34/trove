"""AniList progress sync for manga / manhwa (Kavita+ style "scrobbling").

Each user pastes their own AniList access token (Settings → Account). When they
finish a chapter, Trove sets their AniList list entry for that series to the
highest chapter number they've finished (never lowering what AniList already
has), and to COMPLETED when the series' total is reached.

The series is matched by its `anilist_id` (set when AniList metadata is applied,
or by hand), otherwise by searching AniList for the series name; the match is
remembered.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import Item, ReadingProgress, ReadStatus, Series, UserIntegration

log = logging.getLogger(__name__)
URL = "https://graphql.anilist.co"


class AniListError(Exception):
    pass


async def _gql(token: str, query: str, variables: dict[str, Any]) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(
            URL,
            json={"query": query, "variables": variables},
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code == 401 or r.status_code == 400 and "Invalid token" in r.text:
        raise AniListError("AniList rejected the token (expired or revoked)")
    if r.status_code >= 400 or body.get("errors"):
        msg = (body.get("errors") or [{}])[0].get("message") or f"AniList said {r.status_code}"
        raise AniListError(msg)
    return body.get("data") or {}


async def viewer(token: str) -> dict[str, Any]:
    data = await _gql(token, "query { Viewer { id name } }", {})
    v = data.get("Viewer") or {}
    if not v.get("id"):
        raise AniListError("Couldn't read your AniList account with that token")
    return v


async def find_media(token: str, name: str) -> int | None:
    data = await _gql(
        token,
        "query ($s: String) { Media(search: $s, type: MANGA) { id } }",
        {"s": name},
    )
    media = data.get("Media") or {}
    return int(media["id"]) if media.get("id") else None


def _chapter_number(item: Item) -> float | None:
    from trove.api.v1.series import classify

    c = classify(item)
    return c["number"] if c["kind"] == "chapter" else None


async def push_progress(session: AsyncSession, user_id: int, item: Item) -> dict[str, Any] | None:
    """Sync this user's progress on item's series. Returns what was sent, or None."""
    from sqlalchemy.orm import selectinload

    if item.series_id is None:
        return None
    integration = await session.scalar(
        select(UserIntegration).where(
            UserIntegration.user_id == user_id,
            UserIntegration.provider == "anilist",
            UserIntegration.enabled.is_(True),
            UserIntegration.sync_progress.is_(True),
        )
    )
    if integration is None:
        return None
    series = await session.get(Series, item.series_id)
    if series is None:
        return None
    token = integration.access_token
    try:
        media_id = int(series.anilist_id) if series.anilist_id else await find_media(token, series.name)
        if media_id is None:
            return None
        if not series.anilist_id:
            series.anilist_id = str(media_id)

        finished = (
            await session.execute(
                select(Item)
                .join(ReadingProgress, ReadingProgress.item_id == Item.id)
                .where(
                    Item.series_id == series.id,
                    ReadingProgress.user_id == user_id,
                    ReadingProgress.status == ReadStatus.FINISHED,
                )
                .options(selectinload(Item.files))
            )
        ).scalars().all()
        numbers = [n for n in (_chapter_number(i) for i in finished) if n is not None]
        if not numbers:
            return None
        chapter = int(max(numbers))

        current = await _gql(
            token,
            "query ($m: Int, $u: Int) { MediaList(mediaId: $m, userId: $u) { progress status } "
            "Media(id: $m) { chapters } }",
            {"m": media_id, "u": int(integration.remote_user_id or 0)},
        ) if integration.remote_user_id else {}
        remote = (current.get("MediaList") or {}).get("progress") or 0
        total = (current.get("Media") or {}).get("chapters")
        if chapter <= remote:
            await session.commit()
            return None
        status = "COMPLETED" if total and chapter >= total else "CURRENT"
        await _gql(
            token,
            "mutation ($m: Int, $p: Int, $s: MediaListStatus) "
            "{ SaveMediaListEntry(mediaId: $m, progress: $p, status: $s) { id progress status } }",
            {"m": media_id, "p": chapter, "s": status},
        )
        import datetime as dt

        integration.last_sync_at = dt.datetime.now(dt.UTC)
        integration.last_error = None
        await session.commit()
        return {"media_id": media_id, "progress": chapter, "status": status}
    except (AniListError, httpx.HTTPError) as exc:
        integration.last_error = str(exc)[:500]
        await session.commit()
        log.warning("AniList sync failed: %s", exc)
        return None
