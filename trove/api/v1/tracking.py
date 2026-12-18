"""Per-user trackers (Settings → Account → Tracking) and per-book / per-series opt-out."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_user
from trove.db import get_session
from trove.models import Item, Series, TrackingExclusion, User, UserIntegration
from trove.tracking import TRACKERS, library_ids

router = APIRouter(tags=["tracking"])


async def _row(session: AsyncSession, user_id: int, provider: str) -> UserIntegration | None:
    return await session.scalar(
        select(UserIntegration).where(UserIntegration.user_id == user_id, UserIntegration.provider == provider)
    )


def _out(name: str, row: UserIntegration | None) -> dict[str, Any]:
    t = TRACKERS[name]
    return {
        "provider": name,
        "label": t.label,
        "note": t.note,
        "experimental": t.experimental,
        "media": [m.value for m in t.media],
        "fields": list(t.connect_fields),
        "connected": row is not None,
        "username": row.remote_username if row else None,
        "sync": bool(row and row.enabled and row.sync_progress),
        "library_ids": library_ids(row) if row else None,
        "last_sync_at": row.last_sync_at if row else None,
        "last_error": row.last_error if row else None,
    }


@router.get("/tracking")
async def list_trackers(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> list[dict]:
    return [_out(name, await _row(session, user.id, name)) for name in TRACKERS]


class ConnectIn(BaseModel):
    fields: dict[str, str]


@router.put("/tracking/{provider}")
async def connect(provider: str, body: ConnectIn, session: AsyncSession = Depends(get_session),
                  user: User = Depends(current_user)) -> dict:
    from trove.api.access import require
    from trove.tracking.providers import CONNECT, TrackerError

    require(user, "tracking")
    if provider not in TRACKERS:
        raise HTTPException(404, "Unknown tracker")
    try:
        result = await CONNECT[provider](body.fields)
    except TrackerError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - network trouble reaches the user as a message
        raise HTTPException(502, f"Couldn't reach {TRACKERS[provider].label}: {exc}") from exc
    row = await _row(session, user.id, provider) or UserIntegration(user_id=user.id, provider=provider)
    row.access_token = result["secret"]
    row.remote_user_id = result.get("remote_id") or None
    row.remote_username = result.get("username")
    row.enabled = True
    row.sync_progress = True
    row.last_error = None
    session.add(row)
    await session.commit()
    return _out(provider, row)


class SettingsIn(BaseModel):
    sync: bool | None = None
    # null = every library
    library_ids: list[int] | None = None


@router.patch("/tracking/{provider}")
async def update(provider: str, body: SettingsIn, session: AsyncSession = Depends(get_session),
                 user: User = Depends(current_user)) -> dict:
    row = await _row(session, user.id, provider)
    if row is None:
        raise HTTPException(404, "Not connected")
    if body.sync is not None:
        row.sync_progress = body.sync
    if "library_ids" in body.model_fields_set:
        row.library_ids = json.dumps(sorted(set(body.library_ids))) if body.library_ids else None
    await session.commit()
    return _out(provider, row)


# Recent titles a "Sync now" re-sends. Each is a call to the tracker, so keep it small.
SYNC_NOW_LIMIT = 10


@router.post("/tracking/{provider}/sync")
async def sync_now(provider: str, session: AsyncSession = Depends(get_session),
                   user: User = Depends(current_user)) -> dict:
    """Re-send the most recently read titles to one tracker, now."""
    from trove.api.access import require
    from trove.models import ReadingProgress
    from trove.tracking import mark, sync_item

    require(user, "tracking")
    if provider not in TRACKERS:
        raise HTTPException(404, "Unknown tracker")
    row = await _row(session, user.id, provider)
    if row is None:
        raise HTTPException(404, "Not connected")
    if not (row.enabled and row.sync_progress):
        raise HTTPException(400, "Turn on Sync for this tracker first")
    item_ids = list(await session.scalars(
        select(ReadingProgress.item_id)
        .where(ReadingProgress.user_id == user.id)
        .order_by(ReadingProgress.last_read_at.desc().nulls_last(), ReadingProgress.id.desc())
        .limit(SYNC_NOW_LIMIT)
    ))
    sent = skipped = failed = 0
    for item_id in item_ids:
        result = (await sync_item(session, user.id, item_id, force=True, only=provider)).get(provider, "skipped")
        if result == "sent":
            sent += 1
        elif result == "skipped":
            skipped += 1
        else:
            failed += 1
    await session.refresh(row)
    if not failed:
        mark(row, None)  # nothing failed this time, so an old error no longer applies
        await session.commit()
    return {"checked": len(item_ids), "sent": sent, "skipped": skipped, "failed": failed, "tracker": _out(provider, row)}


@router.delete("/tracking/{provider}", status_code=204)
async def disconnect(provider: str, session: AsyncSession = Depends(get_session),
                     user: User = Depends(current_user)) -> None:
    row = await _row(session, user.id, provider)
    if row is not None:
        await session.delete(row)
        await session.commit()


# -- per book / per series ---------------------------------------------------------------


class ExcludeIn(BaseModel):
    excluded: bool


async def _exclusion(session: AsyncSession, user_id: int, item_id: int | None, series_id: int | None):
    return await session.scalar(select(TrackingExclusion).where(
        TrackingExclusion.user_id == user_id,
        TrackingExclusion.item_id.is_(None) if item_id is None else TrackingExclusion.item_id == item_id,
        TrackingExclusion.series_id.is_(None) if series_id is None else TrackingExclusion.series_id == series_id,
    ))


async def _set(session: AsyncSession, user_id: int, item_id: int | None, series_id: int | None, excluded: bool) -> dict:
    row = await _exclusion(session, user_id, item_id, series_id)
    if excluded and row is None:
        session.add(TrackingExclusion(user_id=user_id, item_id=item_id, series_id=series_id))
    elif not excluded and row is not None:
        await session.delete(row)
    await session.commit()
    return {"excluded": excluded}


@router.get("/items/{item_id}/tracking")
async def item_tracking(item_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    from trove.api.access import check_item_async

    item = await session.get(Item, item_id)
    await check_item_async(session, user, item)
    own = await _exclusion(session, user.id, item_id, None) is not None
    by_series = bool(item.series_id) and await _exclusion(session, user.id, None, item.series_id) is not None
    return {"excluded": own or by_series, "by_series": by_series}


@router.put("/items/{item_id}/tracking")
async def set_item_tracking(item_id: int, body: ExcludeIn, session: AsyncSession = Depends(get_session),
                            user: User = Depends(current_user)) -> dict:
    from trove.api.access import check_item_async

    await check_item_async(session, user, await session.get(Item, item_id))
    return await _set(session, user.id, item_id, None, body.excluded)


@router.get("/series/{series_id}/tracking")
async def series_tracking(series_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    if await session.get(Series, series_id) is None:
        raise HTTPException(404, "Series not found")
    return {"excluded": await _exclusion(session, user.id, None, series_id) is not None}


@router.put("/series/{series_id}/tracking")
async def set_series_tracking(series_id: int, body: ExcludeIn, session: AsyncSession = Depends(get_session),
                              user: User = Depends(current_user)) -> dict:
    from trove.api.access import allowed_libraries

    s = await session.get(Series, series_id)
    allowed = allowed_libraries(user)
    if s is None or (allowed is not None and s.library_id not in allowed):
        raise HTTPException(404, "Series not found")
    return await _set(session, user.id, None, series_id, body.excluded)
