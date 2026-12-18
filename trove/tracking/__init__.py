"""Per-user reading trackers: Hardcover, StoryGraph, AniList, MangaUpdates.

Every account is the user's own. When their reading status or progress changes
(web reader, KOReader, Kobo), each connected tracker that wants that kind of
book gets it, unless the user left the library out for that tracker, or kept
the book (or its series) out of tracking altogether.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import Item, MediaType, TrackingExclusion, UserIntegration

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Tracker:
    name: str
    label: str
    media: tuple[MediaType, ...]
    connect_fields: tuple[str, ...]
    note: str = ""
    experimental: bool = False


TRACKERS: dict[str, Tracker] = {
    t.name: t
    for t in (
        Tracker(
            "hardcover", "Hardcover", (MediaType.BOOK, MediaType.AUDIOBOOK), ("token",),
            "Reading status. Your token also gives you Hardcover metadata with your own quota.",
        ),
        Tracker(
            "storygraph", "The StoryGraph", (MediaType.BOOK, MediaType.AUDIOBOOK), ("remember_token",),
            "Reading status and progress. StoryGraph has no public API, so Trove signs in with your "
            "browser cookie; it can stop working when StoryGraph changes its site.",
            experimental=True,
        ),
        Tracker(
            "anilist", "AniList", (MediaType.COMIC,), ("token",),
            "Manga and manhwa chapters read, per series.",
        ),
        Tracker(
            "readwise", "Readwise", (), ("token",),
            "Your highlights and notes, from the web reader, KOReader and Kobo, as you make them.",
        ),
        Tracker(
            "mangaupdates", "MangaUpdates", (MediaType.COMIC,), ("username", "password"),
            "Manga and manhwa chapters read, on your reading list. Your password is only used to "
            "sign in once; Trove keeps the session, not the password.",
        ),
    )
}


def library_ids(integration: UserIntegration) -> list[int] | None:
    try:
        ids = json.loads(integration.library_ids) if integration.library_ids else None
    except (TypeError, json.JSONDecodeError):
        return None
    return [int(i) for i in ids] if isinstance(ids, list) and ids else None


async def excluded(session: AsyncSession, user_id: int, item: Item) -> bool:
    conds = [TrackingExclusion.item_id == item.id]
    if item.series_id:
        conds.append(TrackingExclusion.series_id == item.series_id)
    hit = await session.scalar(
        select(TrackingExclusion.id).where(TrackingExclusion.user_id == user_id, or_(*conds)).limit(1)
    )
    return hit is not None


async def wants(session: AsyncSession, integration: UserIntegration, item: Item) -> bool:
    """Should this tracker get this item for this user?"""
    tracker = TRACKERS.get(integration.provider)
    if tracker is None or not integration.enabled or not integration.sync_progress:
        return False
    if item.media_type not in tracker.media:
        return False
    only = library_ids(integration)
    if only is not None and item.library_id not in only:
        return False
    return not await excluded(session, integration.user_id, item)


# What was last sent per (user, item, tracker): status and progress in 10% steps.
# Page turns send progress constantly; trackers only need to hear about real changes.
_sent: dict[tuple[int, int, str], tuple[str, int]] = {}


async def _state(session: AsyncSession, user_id: int, item_id: int) -> tuple[str, int] | None:
    from trove.models import ReadingProgress

    p = await session.scalar(
        select(ReadingProgress).where(ReadingProgress.user_id == user_id, ReadingProgress.item_id == item_id)
    )
    if p is None:
        return None
    return (str(p.status.value if hasattr(p.status, "value") else p.status), int((p.percent or 0) // 10))


def mark(integration: UserIntegration, error: str | None) -> None:
    if error:
        integration.last_error = error[:500]
    else:
        integration.last_error = None
        integration.last_sync_at = dt.datetime.now(dt.UTC)


async def sync_item(session: AsyncSession, user_id: int, item_id: int, force: bool = False,
                    only: str | None = None) -> dict[str, str]:
    """Send this user's state for one item to every tracker that wants it
    (or just `only`). Returns {provider: "sent" | "skipped" | error}. Never raises."""
    from sqlalchemy.orm import selectinload

    from trove.tracking import providers

    item = await session.get(Item, item_id, options=[selectinload(Item.files)])
    if item is None:
        return {}
    rows = await session.execute(
        select(UserIntegration).where(
            UserIntegration.user_id == user_id,
            UserIntegration.provider.in_([only] if only else list(TRACKERS)),
        )
    )
    out: dict[str, str] = {}
    state = await _state(session, user_id, item.id)
    for integration in rows.scalars():
        key = (user_id, item.id, integration.provider)
        try:
            if not await wants(session, integration, item) or state is None or (not force and _sent.get(key) == state):
                out[integration.provider] = "skipped"
                continue
            push = providers.PUSH[integration.provider]
            sent = await push(session, integration, item)
            _sent[key] = state
            mark(integration, None)
            out[integration.provider] = "sent" if sent else "skipped"
        except Exception as exc:  # noqa: BLE001 - one tracker never blocks the others
            log.warning("%s sync failed for item %s: %s", integration.provider, item_id, exc)
            mark(integration, str(exc))
            out[integration.provider] = str(exc)
        await session.commit()
    return out


async def sync_in_background(user_id: int, item_id: int) -> None:
    """For BackgroundTasks / create_task: own session, never raises."""
    from trove.db import session_scope

    try:
        async with session_scope() as session:
            await sync_item(session, user_id, item_id)
    except Exception:  # noqa: BLE001
        log.warning("tracking sync crashed for item %s", item_id, exc_info=True)


def schedule(user_id: int, item_id: int) -> None:
    """Fire and forget from code that has no BackgroundTasks (kosync)."""
    import asyncio

    try:
        asyncio.get_running_loop().create_task(sync_in_background(user_id, item_id))
    except RuntimeError:
        pass
