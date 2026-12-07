"""KOReader progress sync, compatible with koreader-sync-server.

Point KOReader's built-in "Progress sync" plugin at `<TROVE_EXTERNAL_URL>/kosync`
(Settings → Progress sync → Custom sync server) and log in with the sync
username/password set in Trove → Settings → KOReader.

Protocol (KOReader's kosync plugin):
  POST /users/create       {username, password}      password is md5(plain)
  GET  /users/auth         headers x-auth-user / x-auth-key
  PUT  /syncs/progress     {document, progress, percentage, device, device_id}
  GET  /syncs/progress/:document
"""

from __future__ import annotations

import datetime as dt
import re
import time

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.db import get_session
from trove.models import KoreaderAlias, KosyncDocument, MediaFile, ReadingProgress, ReadStatus, User
from trove.security import verify_password

router = APIRouter(prefix="/kosync", tags=["kosync"], include_in_schema=False)

MEDIA = "application/vnd.koreader.v1+json"
FINISHED = 0.97
_DOC_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _json(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type=MEDIA)


def _unauthorized() -> JSONResponse:
    return _json({"code": 2001, "message": "Unauthorized"}, 401)


def _sync_allowed(user: User) -> bool:
    from trove.api.access import permissions

    return bool(permissions(user).get("koreader"))


async def kosync_user(
    x_auth_user: str | None = Header(default=None),
    x_auth_key: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> User | None:
    if not x_auth_user or not x_auth_key:
        return None
    from trove import ratelimit

    key = f"kosync:{x_auth_user.lower()}"
    ratelimit.check(key)
    user = await session.scalar(select(User).where(User.kosync_username == x_auth_user))
    # KOReader sends md5(password); that md5 is what we stored the hash of.
    if (
        user is not None
        and user.is_active
        and user.kosync_key_hash
        and verify_password(x_auth_key.lower(), user.kosync_key_hash)
    ):
        ratelimit.succeeded(key)
        return user if _sync_allowed(user) else None
    # Or an API key used as the sync password (the Trove plugin sets this up).
    from trove import apikeys

    by_key = await apikeys.user_for_sync(session, x_auth_user, x_auth_key)
    if by_key is not None:
        ratelimit.succeeded(key)
        return by_key if _sync_allowed(by_key) else None
    ratelimit.failed(key)
    return None


@router.post("/users/create")
async def create_user() -> JSONResponse:
    # Accounts come from Trove; a sync login is set per user in Settings. 402 is
    # what koreader-sync-server returns when registration is not possible, and
    # KOReader shows the message.
    return _json(
        {
            "code": 2005,
            "message": "Set your KOReader sync login in Trove → Settings → KOReader, then use Login.",
        },
        402,
    )


@router.get("/users/auth")
async def auth(user: User | None = Depends(kosync_user)) -> JSONResponse:
    if user is None:
        return _unauthorized()
    return _json({"authorized": "OK"})


@router.get("/healthcheck")
async def healthcheck() -> JSONResponse:
    return _json({"state": "OK"})


@router.put("/syncs/progress")
async def put_progress(
    request: Request,
    user: User | None = Depends(kosync_user),
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    if user is None:
        return _unauthorized()
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    document = str(body.get("document") or "")[:64]
    if (
        not _DOC_RE.match(document)
        or body.get("progress") is None
        or body.get("percentage") is None
    ):
        return _json({"code": 2003, "message": "Invalid request"}, 403)
    try:
        percentage = max(0.0, min(1.0, float(body.get("percentage"))))
    except (TypeError, ValueError):
        return _json({"code": 2003, "message": "Invalid request"}, 403)

    now = int(time.time())
    row = await session.scalar(
        select(KosyncDocument).where(
            KosyncDocument.user_id == user.id, KosyncDocument.document == document
        )
    )
    if row is None:
        row = KosyncDocument(user_id=user.id, document=document)
        session.add(row)
    row.progress = str(body.get("progress"))[:4000]
    row.percentage = percentage
    row.device = str(body.get("device") or "")[:128] or None
    row.device_id = str(body.get("device_id") or "")[:128] or None
    row.timestamp = now

    item_id = await _mirror(session, user.id, document, percentage, row.device)
    from trove import kodevices

    await kodevices.seen(session, user.id, row.device_id, model=row.device, item_id=item_id)
    if item_id is not None:
        from trove import sessions

        await sessions.record(session, user.id, item_id, sessions.device_label(None, f"KOReader ({row.device})"
                                                                               if row.device else "KOReader"),
                              round(percentage * 100, 2))
    await session.commit()
    if item_id is not None:
        from trove import tracking

        tracking.schedule(user.id, item_id)
    return _json({"document": document, "timestamp": now})


@router.get("/syncs/progress/{document}")
async def get_progress(
    document: str,
    user: User | None = Depends(kosync_user),
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    if user is None:
        return _unauthorized()
    row = await session.scalar(
        select(KosyncDocument).where(
            KosyncDocument.user_id == user.id, KosyncDocument.document == document[:64]
        )
    )
    if row is None:
        return _json({})
    return _json(
        {
            "document": row.document,
            "progress": row.progress,
            "percentage": row.percentage,
            "device": row.device,
            "device_id": row.device_id,
            "timestamp": row.timestamp,
        }
    )


async def item_for_hash(session: AsyncSession, document: str) -> int | None:
    """The library item a KOReader document hash belongs to: a library file,
    or a screen-sized comic copy Trove sent to an e-reader."""
    item_id = await session.scalar(
        select(MediaFile.item_id).where(MediaFile.koreader_hash == document).limit(1)
    )
    if item_id is None:
        item_id = await session.scalar(select(KoreaderAlias.item_id).where(KoreaderAlias.hash == document))
    return item_id


async def _mirror(
    session: AsyncSession, user_id: int, document: str, percentage: float, device: str | None
) -> int | None:
    """Copy the percentage onto the matching library item, if there is one.
    Returns the item id."""
    item_id = await item_for_hash(session, document)
    if item_id is None:
        return None
    now = dt.datetime.now(dt.UTC)
    progress = await session.scalar(
        select(ReadingProgress).where(
            ReadingProgress.user_id == user_id, ReadingProgress.item_id == item_id
        )
    )
    if progress is None:
        progress = ReadingProgress(user_id=user_id, item_id=item_id, started_at=now)
        session.add(progress)
    progress.percent = round(percentage * 100, 2)
    progress.source = "koreader"
    progress.last_read_at = now
    if percentage >= FINISHED:
        progress.status = ReadStatus.FINISHED
        progress.finished_at = progress.finished_at or now
    elif percentage > 0:
        progress.status = ReadStatus.READING
    return item_id


# -- Trove plugin extensions -------------------------------------------------
# Called by the Trove KOReader plugin (trove/koreader_plugin), with the same
# kosync credentials. Stock KOReader never calls these.

_STATUS = {
    "complete": ReadStatus.FINISHED,
    "finished": ReadStatus.FINISHED,
    "reading": ReadStatus.READING,
    "abandoned": ReadStatus.ABANDONED,
    "on_hold": ReadStatus.ABANDONED,
}


async def _item_for(session: AsyncSession, document: str) -> int | None:
    return await item_for_hash(session, document[:64])


@router.put("/trove/status")
async def put_status(
    request: Request,
    user: User | None = Depends(kosync_user),
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    if user is None:
        return _unauthorized()
    body = await request.json()
    status = _STATUS.get(str(body.get("status") or "").lower())
    item_id = await _item_for(session, str(body.get("document") or ""))
    if status is None:
        return _json({"code": 2003, "message": "Unknown status"}, 400)
    if item_id is None:
        return _json({"code": 2004, "message": "That book isn't in a Trove library"}, 404)
    now = dt.datetime.now(dt.UTC)
    progress = await session.scalar(
        select(ReadingProgress).where(
            ReadingProgress.user_id == user.id, ReadingProgress.item_id == item_id
        )
    )
    if progress is None:
        progress = ReadingProgress(user_id=user.id, item_id=item_id, started_at=now)
        session.add(progress)
    progress.status = status
    progress.source = "koreader"
    progress.last_read_at = now
    if status == ReadStatus.FINISHED:
        progress.percent = 100.0
        progress.finished_at = progress.finished_at or now
    await session.commit()
    from trove import tracking

    tracking.schedule(user.id, item_id)
    return _json({"item_id": item_id, "status": status.value})


@router.put("/trove/annotations")
async def put_annotations(
    request: Request,
    user: User | None = Depends(kosync_user),
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    """Replace this user's KOReader highlights for one book."""
    from sqlalchemy import delete

    from trove.models import Bookmark

    if user is None:
        return _unauthorized()
    body = await request.json()
    item_id = await _item_for(session, str(body.get("document") or ""))
    if item_id is None:
        return _json({"code": 2004, "message": "That book isn't in a Trove library"}, 404)
    known = set((await session.execute(
        select(Bookmark.highlight_text).where(
            Bookmark.user_id == user.id, Bookmark.item_id == item_id, Bookmark.color.like("koreader%"))
    )).scalars())
    await session.execute(
        delete(Bookmark).where(
            Bookmark.user_id == user.id,
            Bookmark.item_id == item_id,
            Bookmark.color.like("koreader%"),
        )
    )
    saved = 0
    fresh: list[Bookmark] = []
    for a in (body.get("annotations") or [])[:5000]:
        if not isinstance(a, dict):
            continue
        row = Bookmark(
                user_id=user.id,
                item_id=item_id,
                locator=str(a.get("locator") or a.get("page") or "")[:4000] or "koreader",
                title=str(a.get("chapter") or "")[:512] or None,
                note=(str(a["note"])[:10000] if a.get("note") else None),
                highlight_text=(str(a["text"])[:20000] if a.get("text") else None),
                # The colour column doubles as the source marker, so a re-push
                # replaces KOReader's highlights without touching web ones.
                color=("koreader:" + str(a.get("color") or "yellow"))[:16],
        )
        session.add(row)
        if row.highlight_text and row.highlight_text not in known:
            fresh.append(row)
        saved += 1
    await session.commit()
    if fresh:
        import asyncio

        from trove.highlights import push_readwise_background

        asyncio.get_running_loop().create_task(push_readwise_background(user.id, [b.id for b in fresh]))
    return _json({"item_id": item_id, "saved": saved})
