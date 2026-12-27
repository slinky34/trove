"""Reading progress, and pushing it out to Hardcover."""

from __future__ import annotations

import datetime as dt
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove import reading
from trove.api.deps import current_user
from trove.db import get_session
from trove.models import Item, MediaType, ReadingProgress, ReadStatus, User, UserIntegration
from trove.schemas import ProgressOut, ProgressUpdate

log = logging.getLogger(__name__)
router = APIRouter(prefix="/progress", tags=["progress"])

FINISHED_THRESHOLD = reading.FINISHED_AT


@router.get("/{item_id}", response_model=ProgressOut)
async def get_progress(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> ProgressOut:
    progress = await _get(session, user.id, item_id)
    if progress is None:
        return ProgressOut(status=ReadStatus.UNREAD, percent=0.0)
    return ProgressOut.model_validate(progress)


# Gaps longer than this between progress updates count as a break, not reading.
SESSION_GAP = 300


async def _record_time(session: AsyncSession, user_id: int, item_id: int,
                       last: dt.datetime | None, now: dt.datetime) -> None:
    """Add the time since the last progress update to today's reading log."""
    from trove.models import ReadingDay

    if last is None:
        return
    if last.tzinfo is None:
        last = last.replace(tzinfo=dt.UTC)
    gap = (now - last).total_seconds()
    if gap <= 0 or gap > SESSION_GAP:
        return
    day = now.astimezone().date()  # the server's own day, which is what the statistics call today
    row = await session.scalar(
        select(ReadingDay).where(ReadingDay.user_id == user_id, ReadingDay.item_id == item_id, ReadingDay.day == day)
    )
    if row is None:
        session.add(ReadingDay(user_id=user_id, item_id=item_id, day=day, seconds=gap))
    else:
        row.seconds = (row.seconds or 0) + gap


@router.put("/{item_id}", response_model=ProgressOut)
async def set_progress(
    item_id: int,
    payload: ProgressUpdate,
    background: BackgroundTasks,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> ProgressOut:
    item = await session.get(Item, item_id)
    from trove.api.access import check_item_async

    await check_item_async(session, user, item)

    now = dt.datetime.now(dt.UTC)
    progress = await _get(session, user.id, item_id)
    if progress is None:
        progress = ReadingProgress(user_id=user.id, item_id=item_id, started_at=now)
        session.add(progress)
    else:
        await _record_time(session, user.id, item_id, progress.last_read_at, now)

    if payload.percent is not None:
        progress.percent = payload.percent
    if payload.locator is not None:
        progress.locator = payload.locator
    if payload.page is not None:
        progress.page = payload.page
    if payload.audio_position_seconds is not None:
        progress.audio_position_seconds = payload.audio_position_seconds
    progress.source = payload.source
    progress.last_read_at = now
    from trove import sessions

    await sessions.record(
        session, user.id, item_id, sessions.device_label(request.headers.get("user-agent")),
        payload.audio_position_seconds if payload.audio_position_seconds is not None else payload.percent, now,
    )

    # The readers say "reading" on every page, also on the last one. Comics count
    # their own pages and say "finished" themselves.
    counts_itself = item.media_type == MediaType.COMIC
    if payload.status == ReadStatus.FINISHED:
        reading.finish(progress, now)
    elif payload.status == ReadStatus.READING and (counts_itself or not progress.percent):
        reading.read_on(progress, item.media_type, now)
    elif payload.status in (None, ReadStatus.READING):
        reading.moved(progress, item.media_type, now)
    else:
        progress.status = payload.status

    if progress.started_at is None:
        progress.started_at = now

    await session.commit()
    await session.refresh(progress)

    # Trackers (Hardcover, StoryGraph, AniList, MangaUpdates) after the response:
    # a tracker outage must never fail or slow the reader's save.
    from trove import tracking

    background.add_task(tracking.sync_in_background, user.id, item.id)

    return ProgressOut.model_validate(progress)


async def anilist_sync(user_id: int, item_id: int) -> None:
    """Background: push manga progress to AniList (never raises)."""
    from trove import anilist
    from trove.db import session_scope

    try:
        async with session_scope() as session:
            from sqlalchemy.orm import selectinload

            item = await session.get(Item, item_id, options=[selectinload(Item.files)])
            if item is not None:
                await anilist.push_progress(session, user_id, item)
    except Exception:  # noqa: BLE001
        log.warning("AniList sync crashed for item %s", item_id, exc_info=True)


@router.get("", response_model=list[ProgressOut])
async def list_reading(
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> list[ProgressOut]:
    rows = await session.execute(
        select(ReadingProgress)
        .where(
            ReadingProgress.user_id == user.id,
            ReadingProgress.status.in_(reading.IN_PROGRESS),
        )
        .order_by(ReadingProgress.last_read_at.desc())
        .limit(50)
    )
    return [ProgressOut.model_validate(p) for p in rows.scalars()]


async def _get(session: AsyncSession, user_id: int, item_id: int) -> ReadingProgress | None:
    return await session.scalar(
        select(ReadingProgress).where(
            ReadingProgress.user_id == user_id, ReadingProgress.item_id == item_id
        )
    )


async def push_to_hardcover(
    session: AsyncSession, user_id: int, item: Item, progress: ReadingProgress
) -> bool:
    """Mirror the local reading *status* to Hardcover.

    Only status is pushed, not a percentage. Hardcover models progress as reads
    against an edition, and we usually do not know which edition the user's file
    corresponds to — writing a page count against the wrong edition produces
    visibly wrong numbers on their profile. Status is always safe.
    """
    from trove.metadata.hardcover import (
        STATUS_CURRENTLY_READING,
        STATUS_DID_NOT_FINISH,
        STATUS_PAUSED,
        STATUS_READ,
        STATUS_WANT_TO_READ,
        HardcoverClient,
    )

    if not item.hardcover_id:
        return False

    integration = await session.scalar(
        select(UserIntegration).where(
            UserIntegration.user_id == user_id,
            UserIntegration.provider == "hardcover",
            UserIntegration.enabled.is_(True),
            UserIntegration.sync_progress.is_(True),
        )
    )
    if integration is None or not integration.remote_user_id:
        return False

    status_map = {
        ReadStatus.READING: STATUS_CURRENTLY_READING,
        ReadStatus.REREADING: STATUS_CURRENTLY_READING,
        ReadStatus.ON_HOLD: STATUS_PAUSED,
        ReadStatus.SKIMMED: STATUS_READ,
        ReadStatus.FINISHED: STATUS_READ,
        ReadStatus.ABANDONED: STATUS_DID_NOT_FINISH,
        ReadStatus.WANT_TO_READ: STATUS_WANT_TO_READ,
    }
    status_id = status_map.get(progress.status)
    if status_id is None:
        return False

    # Skip no-op pushes; the daily quota is small and shared with scanning.
    if (
        progress.synced_percent is not None
        and abs(progress.synced_percent - progress.percent) < 1.0
    ):
        if progress.status != ReadStatus.FINISHED or progress.synced_percent >= FINISHED_THRESHOLD:
            return False

    async with HardcoverClient(integration.access_token) as client:
        changed = await client.set_reading_status(
            int(integration.remote_user_id), int(item.hardcover_id), status_id
        )

    progress.synced_percent = progress.percent
    progress.synced_at = dt.datetime.now(dt.UTC)
    integration.last_sync_at = progress.synced_at
    integration.last_error = None
    session.add_all([progress, integration])
    await session.commit()
    return changed


@router.get("/sessions/recent")
async def recent_sessions(
    item_id: int | None = None,
    limit: int = 50,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> list[dict]:
    """Your sittings with books and audiobooks, newest first (optionally one item's)."""
    from trove.models import ListeningSession

    stmt = (
        select(ListeningSession, Item.title, Item.media_type)
        .join(Item, Item.id == ListeningSession.item_id)
        .where(ListeningSession.user_id == user.id, ListeningSession.seconds >= 30)
        .order_by(ListeningSession.ended_at.desc())
        .limit(min(max(limit, 1), 200))
    )
    if item_id:
        stmt = stmt.where(ListeningSession.item_id == item_id)
    rows = (await session.execute(stmt)).all()
    return [
        {"id": s.id, "item_id": s.item_id, "title": title, "media_type": mt.value if hasattr(mt, "value") else mt,
         "device": s.device, "started_at": s.started_at, "ended_at": s.ended_at, "seconds": round(s.seconds),
         "start_position": s.start_position, "end_position": s.end_position}
        for s, title, mt in rows
    ]
