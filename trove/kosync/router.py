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

from trove import reading
from trove.db import get_session
from trove.models import (
    Item,
    KoreaderAlias,
    KosyncDocument,
    MediaFile,
    ReadingProgress,
    ReadStatus,
    User,
)
from trove.security import verify_password

router = APIRouter(prefix="/kosync", tags=["kosync"], include_in_schema=False)

MEDIA = "application/vnd.koreader.v1+json"
_DOC_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _json(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type=MEDIA)


def _unauthorized() -> JSONResponse:
    return _json({"code": 2001, "message": "Unauthorized"}, 401)


def _sync_allowed(user: User) -> bool:
    from trove.api.access import permissions

    return bool(permissions(user).get("koreader"))


async def kosync_user(
    request: Request,
    x_auth_user: str | None = Header(default=None),
    x_auth_key: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> User | None:
    from trove.api.access import bind_viewer

    user = await _kosync_user(x_auth_user, x_auth_key, session, request)
    return await bind_viewer(session, user) if user is not None else None


async def _kosync_user(
    x_auth_user: str | None, x_auth_key: str | None, session: AsyncSession, request: Request
) -> User | None:
    if not x_auth_user or not x_auth_key:
        return None
    from trove import ratelimit

    keys = ratelimit.account_keys("kosync", x_auth_user, request)
    ratelimit.check(*keys)
    user = await session.scalar(select(User).where(User.kosync_username == x_auth_user))
    # KOReader sends md5(password); that md5 is what we stored the hash of.
    if (
        user is not None
        and user.is_active
        and user.kosync_key_hash
        and verify_password(x_auth_key.lower(), user.kosync_key_hash)
    ):
        ratelimit.succeeded(keys[1])
        return user if _sync_allowed(user) else None
    # Or an API key used as the sync password (the Trove plugin sets this up).
    from trove import apikeys

    by_key = await apikeys.user_for_sync(session, x_auth_user, x_auth_key)
    if by_key is not None:
        ratelimit.succeeded(keys[1])
        return by_key if _sync_allowed(by_key) else None
    ratelimit.failed(*keys)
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
        item_id = await session.scalar(select(KoreaderAlias.item_id)
                                       .join(Item, Item.id == KoreaderAlias.item_id)
                                       .where(KoreaderAlias.hash == document))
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
    reading.moved(progress, await session.scalar(select(Item.media_type).where(Item.id == item_id)), now)
    return item_id


# -- Trove plugin extensions -------------------------------------------------
# Called by the Trove KOReader plugin (trove/koreader_plugin), with the same
# kosync credentials. Stock KOReader never calls these.

_STATUS = {
    "complete": ReadStatus.FINISHED,
    "finished": ReadStatus.FINISHED,
    "reading": ReadStatus.READING,
    "abandoned": ReadStatus.ABANDONED,
    "on_hold": ReadStatus.ON_HOLD,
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
    if item_id is None and body.get("item_id") is not None:
        # A chapter the plugin downloaded and has since deleted: it knows the
        # Trove id even when the file's fingerprint isn't on record.
        from trove.api.access import allowed_libraries
        from trove.models import Item

        try:
            item = await session.get(Item, int(body["item_id"]))
        except (TypeError, ValueError):
            item = None
        allowed = allowed_libraries(user)
        if item is not None and (allowed is None or item.library_id in allowed):
            item_id = item.id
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
    progress.source = "koreader"
    progress.last_read_at = now
    if status == ReadStatus.FINISHED:
        progress.percent = 100.0
    if not _agree(status, progress.status):
        await _take(session, progress, status, now)
    await session.commit()
    from trove import tracking

    tracking.schedule(user.id, item_id)
    return _json({"item_id": item_id, "status": status.value})


# KOReader has three, and calls its "abandoned" On hold.
_LOCAL_STATUS = {ReadStatus.FINISHED: "complete", ReadStatus.SKIMMED: "complete",
                 ReadStatus.ABANDONED: "abandoned", ReadStatus.ON_HOLD: "abandoned",
                 ReadStatus.READING: "reading", ReadStatus.REREADING: "reading"}


def _agree(a: ReadStatus, b: ReadStatus | None) -> bool:
    """The same as far as KOReader can tell, so Trove's finer one stays."""
    return a in _LOCAL_STATUS and _LOCAL_STATUS[a] == _LOCAL_STATUS.get(b)


async def _take(session: AsyncSession, p: ReadingProgress, status: ReadStatus, now: dt.datetime) -> None:
    if status == ReadStatus.FINISHED:
        reading.finish(p, now)
    elif status == ReadStatus.READING:
        reading.read_on(p, await session.scalar(select(Item.media_type).where(Item.id == p.item_id)), now)
    else:
        p.status = status


@router.post("/trove/sync")
async def sync_books(
    request: Request,
    user: User | None = Depends(kosync_user),
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    """Two-way reading sync for the books the Trove plugin has on the device.

    The plugin sends, for each downloaded book, where it is on the Kobo and
    when it was last read there. Whichever side was read most recently wins:
    a newer Kobo position is saved here, and for the rest Trove answers with
    its own position (plus KOReader's exact spot, when it has one) so the
    plugin can move the book on the device. Clocks are compared using the
    device's `now`, so a Kobo whose clock is off still syncs the right way.
    """
    from trove.api.access import allowed_libraries
    from trove.models import Item

    if user is None:
        return _unauthorized()
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    books = body.get("books") if isinstance(body, dict) else None
    if not isinstance(books, list):
        return _json({"code": 2003, "message": "Invalid request"}, 403)
    now = dt.datetime.now(dt.UTC)
    now_ts = int(now.timestamp())
    try:
        skew = now_ts - int(body.get("now") or now_ts)
    except (TypeError, ValueError):
        skew = 0
    device = str(body.get("device") or "")[:128] or None
    allowed = allowed_libraries(user)
    out: list[dict] = []
    changed: list[int] = []
    for b in books[:2000]:
        if not isinstance(b, dict):
            continue
        document = str(b.get("document") or "")[:64]
        if document and not _DOC_RE.match(document):
            document = ""
        item_id = await item_for_hash(session, document) if document else None
        if item_id is None:
            try:
                item_id = int(b.get("item_id"))
            except (TypeError, ValueError):
                continue
        item = await session.get(Item, item_id)
        if item is None or (allowed is not None and item.library_id not in allowed):
            continue
        try:
            pct = max(0.0, min(1.0, float(b.get("percentage") or 0)))
            updated = int(b.get("updated") or 0)
        except (TypeError, ValueError):
            continue
        updated = min(updated + skew, now_ts) if updated > 0 else 0
        local_status = _STATUS.get(str(b.get("status") or "").lower())
        progress = await session.scalar(
            select(ReadingProgress).where(
                ReadingProgress.user_id == user.id, ReadingProgress.item_id == item_id
            )
        )
        server_ts = int(progress.last_read_at.timestamp()) if progress and progress.last_read_at else 0
        server_pct = (progress.percent or 0.0) if progress else 0.0
        server_status = progress.status if progress else ReadStatus.UNREAD
        kobo_newer = updated > server_ts + 2
        differs = abs(pct * 100 - server_pct) >= 0.5 or (
            local_status is not None and not _agree(local_status, server_status))
        if kobo_newer and differs and (pct > 0 or local_status is not None):
            when = dt.datetime.fromtimestamp(updated, dt.UTC)
            if progress is None:
                progress = ReadingProgress(user_id=user.id, item_id=item_id, started_at=when)
                session.add(progress)
            progress.percent = round(pct * 100, 2)
            progress.source = "koreader"
            progress.last_read_at = when
            if local_status == ReadStatus.FINISHED:
                progress.percent = 100.0
            if local_status is None:
                reading.moved(progress, item.media_type, when)
            elif not _agree(local_status, server_status):
                await _take(session, progress, local_status, when)
            if document and b.get("progress"):
                row = await session.scalar(
                    select(KosyncDocument).where(
                        KosyncDocument.user_id == user.id, KosyncDocument.document == document
                    )
                )
                if row is None:
                    row = KosyncDocument(user_id=user.id, document=document)
                    session.add(row)
                row.progress = str(b.get("progress"))[:4000]
                row.percentage = pct
                row.device = device
                row.timestamp = updated
            changed.append(item_id)
            out.append({"item_id": item_id, "result": "sent"})
            continue
        if progress is None or server_ts == 0:
            out.append({"item_id": item_id, "result": "same"})
            continue
        same = abs(pct * 100 - server_pct) < 0.5 and (
            _agree(local_status, server_status) if local_status is not None else server_status not in reading.DONE)
        if same or kobo_newer:
            out.append({"item_id": item_id, "result": "same"})
            continue
        entry = {
            "item_id": item_id,
            "result": "trove",
            "percent": server_pct,
            "status": _LOCAL_STATUS.get(server_status),
            "unread": server_status == ReadStatus.UNREAD,
            "updated": server_ts - skew,
        }
        if document:
            row = await session.scalar(
                select(KosyncDocument).where(
                    KosyncDocument.user_id == user.id, KosyncDocument.document == document
                )
            )
            # KOReader's exact spot, if it is the same place Trove has.
            if row and row.progress and abs((row.percentage or 0) * 100 - server_pct) < 1.0:
                entry["progress"] = row.progress
        out.append(entry)
    await session.commit()
    if changed:
        from trove import tracking

        for iid in changed:
            tracking.schedule(user.id, iid)
    return _json({"books": out, "sent": len(changed),
                  "pulled": sum(1 for o in out if o["result"] == "trove")})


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
