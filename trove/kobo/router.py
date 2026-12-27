"""Kobo sync protocol.

A Kobo e-reader can be pointed at a third-party server by rewriting `api_endpoint`
in its config; every store call then arrives here under /kobo/<sync_token>/... The
token in the URL *is* the credential — the device sends no other auth — so it is
generated per device and can be revoked individually.

Status of this module
---------------------
Wired and authenticating; payload shapes follow the protocol as implemented by
calibre-web, which is the de-facto reference. The parts marked TODO need a
physical device to validate, because Kobo's API is undocumented and firmware
versions disagree about which fields are mandatory.

What works here: token auth, device registration/identification, the
initialization handshake, an incremental library sync driven by KoboSyncState,
metadata and download URLs, and reading-state read/write mapped onto
ReadingProgress.

What is deliberately not finished:
  * KEPUB conversion (see `_download_url`) — needs the kepubify binary and a
    cache dir; without it Kobo shows the book but reports progress per-book
    rather than per-chapter.
  * Upstream proxying of endpoints we do not implement.
  * Collections/shelves sync (Kobo "Tags").
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove import reading
from trove.config import get_settings
from trove.crypto import hash_token
from trove.db import get_session
from trove.models import (
    Item,
    ItemCredit,
    KoboDevice,
    KoboSyncState,
    MediaType,
    ReadingProgress,
    ReadStatus,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/kobo/{sync_token}", tags=["kobo"])

# Kobo refuses to page beyond this; sending more in one response makes the device
# drop the whole sync.
SYNC_PAGE_SIZE = 100


async def kobo_device(
    sync_token: str = Path(...), session: AsyncSession = Depends(get_session)
) -> KoboDevice:
    # Looked up by hash: the token itself is never stored.
    device = await session.scalar(
        select(KoboDevice).where(
            KoboDevice.sync_token_hash == hash_token(sync_token),
            KoboDevice.enabled.is_(True),
        )
    )
    if device is None:
        # 401 rather than 404: a wrong token is an auth failure, and the device
        # handles it by prompting the user to re-authenticate.
        raise HTTPException(status_code=401, detail="Unknown sync token")
    from trove.models import User

    owner = await session.get(User, device.user_id)
    if owner is None or not owner.is_active:
        # A disabled account's devices stop syncing too.
        raise HTTPException(status_code=401, detail="Account disabled")
    from trove.api.access import bind_viewer, permissions

    if not permissions(owner).get("kobo"):
        raise HTTPException(status_code=401, detail="Kobo sync is turned off for this account")
    device.last_seen_at = dt.datetime.now(dt.UTC)
    session.add(device)
    await session.commit()
    await bind_viewer(session, owner)
    return device


@router.get("/v1/initialization")
async def initialization(
    request: Request,
    sync_token: str = Path(...),
    device: KoboDevice = Depends(kobo_device),
) -> JSONResponse:
    """Handshake: tells the device which URLs to use for everything else.

    Every resource must be absolute and reachable from the device, which is why
    TROVE_EXTERNAL_URL has to be set correctly for Kobo sync to work at all.
    """
    settings = get_settings()
    base = settings.external_url.rstrip("/")
    # Built from the token the device just sent, since we no longer store it.
    root = f"{base}/kobo/{sync_token}"

    # The device substitutes {ImageId}/{Width}/... itself, so these braces are
    # doubled to survive the f-string and reach the Kobo as literal placeholders.
    image_base = f"{root}/{{ImageId}}/{{Width}}/{{Height}}"
    resources: dict[str, str] = {
        "image_host": base,
        "image_url_template": f"{image_base}/false/image.jpg",
        "image_url_quality_template": f"{image_base}/{{Quality}}/{{IsGreyscale}}/image.jpg",
        "library_sync": f"{root}/v1/library/sync",
        "library_items": f"{root}/v1/library",
        "library_metadata": f"{root}/v1/library/{{Ids}}/metadata",
        "reading_state": f"{root}/v1/library/{{Ids}}/state",
        "content_access_book": f"{root}/v1/library/{{ProductId}}/{{DisplayProfile}}",
        "user_profile": f"{root}/v1/user/profile",
        "user_wishlist": f"{root}/v1/user/wishlist",
        "tags": f"{root}/v1/library/tags",
    }
    # TODO: when kobo_proxy_upstream is on, fetch the real initialization payload
    # from storeapi.kobo.com and merge ours over it, so store/firmware endpoints
    # the device needs keep pointing at Kobo.
    return JSONResponse({"Resources": resources})


@router.get("/v1/library/sync")
async def library_sync(
    request: Request,
    sync_token: str = Path(...),
    device: KoboDevice = Depends(kobo_device),
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    """Incremental sync: return only what changed since this device last synced.

    The device sends x-kobo-synctoken and expects it back; sending the whole
    library every time makes it re-download books it already has.
    """
    since = device.last_sync_at
    synced = await _synced_item_ids(session, device.id)

    stmt = (
        select(Item)
        .where(Item.media_type == MediaType.BOOK)
        .options(
            selectinload(Item.credits).selectinload(ItemCredit.author), selectinload(Item.files)
        )
        .order_by(Item.id)
        .limit(SYNC_PAGE_SIZE)
    )
    from trove.api.access import library_condition
    from trove.models import User

    owner = await session.get(User, device.user_id)
    if owner is not None and (limit := library_condition(owner)) is not None:
        stmt = stmt.where(limit)
    if since is not None:
        # Changed since last time, OR never sent to this device at all.
        stmt = stmt.where((Item.updated_at > since) | (Item.id.notin_(synced or [-1])))
    rows = await session.execute(stmt)
    items = list(rows.scalars())

    entitlements: list[dict[str, Any]] = []
    now = dt.datetime.now(dt.UTC)
    for item in items:
        if not any(f.fmt in ("epub", "kepub") and not f.missing for f in item.files):
            continue  # Kobo only takes EPUB/KEPUB
        is_new = item.id not in synced
        entitlements.append(_entitlement(sync_token, item, new=is_new))
        state = await session.scalar(
            select(KoboSyncState).where(
                KoboSyncState.device_id == device.id, KoboSyncState.item_id == item.id
            )
        )
        if state is None:
            state = KoboSyncState(device_id=device.id, item_id=item.id, synced_at=now)
        state.synced_at = now
        session.add(state)

    device.last_sync_at = now
    session.add(device)
    await session.commit()

    headers = {
        "x-kobo-sync-todo-count": "0",
        # A continuation token would go here when paging; with SYNC_PAGE_SIZE
        # items per call the device simply syncs again until it sees no changes.
        "x-kobo-synctoken": str(int(now.timestamp())),
    }
    return JSONResponse(entitlements, headers=headers)


@router.get("/v1/library/{item_uuid}/metadata")
async def item_metadata(
    item_uuid: str,
    sync_token: str = Path(...),
    device: KoboDevice = Depends(kobo_device),
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    item = await _by_uuid(session, item_uuid, device)
    return JSONResponse([_metadata(sync_token, item)])


@router.get("/v1/library/{item_uuid}/state")
async def get_state(
    item_uuid: str,
    device: KoboDevice = Depends(kobo_device),
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    item = await _by_uuid(session, item_uuid, device)
    progress = await session.scalar(
        select(ReadingProgress).where(
            ReadingProgress.user_id == device.user_id, ReadingProgress.item_id == item.id
        )
    )
    return JSONResponse({"ReadingStates": [_reading_state(item, progress)]})


@router.put("/v1/library/{item_uuid}/state")
async def put_state(
    item_uuid: str,
    request: Request,
    device: KoboDevice = Depends(kobo_device),
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    """The device reporting where the reader got to.

    This is the half of Kobo sync that people actually care about: progress made
    on the device shows up in the web reader and is pushed on to Hardcover by the
    normal progress path.
    """
    body = await request.json()
    states = body.get("ReadingStates") or []
    item = await _by_uuid(session, item_uuid, device)

    now = dt.datetime.now(dt.UTC)
    for state in states:
        progress = await session.scalar(
            select(ReadingProgress).where(
                ReadingProgress.user_id == device.user_id, ReadingProgress.item_id == item.id
            )
        )
        if progress is None:
            progress = ReadingProgress(user_id=device.user_id, item_id=item.id, started_at=now)
            session.add(progress)

        location = (state.get("CurrentBookmark") or {}).get("Location") or {}
        percent = (state.get("CurrentBookmark") or {}).get("ProgressPercent")
        if percent is not None:
            progress.percent = float(percent)
        if location.get("Value"):
            progress.locator = str(location["Value"])

        status = (state.get("StatusInfo") or {}).get("Status")
        if status == "Finished":
            reading.finish(progress, now)
        elif status == "Reading":
            reading.read_on(progress, item.media_type, now)
        progress.source = "kobo"
        progress.last_read_at = now
        session.add(progress)

    await session.commit()
    return JSONResponse(
        {
            "RequestResult": "Success",
            "UpdateResults": [
                {
                    "CurrentBookmarkResult": {"Result": "Success"},
                    "EntitlementId": item.uuid,
                    "StatisticsResult": {"Result": "Success"},
                    "StatusInfoResult": {"Result": "Success"},
                }
            ],
        }
    )


@router.get("/v1/download/{item_uuid}")
async def download(
    item_uuid: str,
    device: KoboDevice = Depends(kobo_device),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """Hand the device the actual EPUB.

    TODO: when settings.kobo_kepubify is on, convert EPUB -> KEPUB here (shelling
    out to `kepubify` into settings.cache_dir, keyed by item uuid + file mtime)
    and serve that instead. KEPUB is what makes a Kobo report per-chapter
    progress; a plain EPUB syncs only whole-book status.
    """
    item = await _by_uuid(session, item_uuid, device)
    settings = get_settings()
    base = settings.external_url.rstrip("/")
    return RedirectResponse(f"{base}/api/v1/items/{item.id}/file?fmt=epub")


# -- payload builders ------------------------------------------------------


def _entitlement(sync_token: str, item: Item, *, new: bool) -> dict:
    """One sync entry. Kobo distinguishes New from Changed and will not create a
    library row for a Changed entitlement it has never seen."""
    payload = {
        "BookEntitlement": _book_entitlement(item),
        "BookMetadata": _metadata(sync_token, item),
        "ReadingState": _reading_state(item, None),
    }
    return {"NewEntitlement" if new else "ChangedEntitlement": payload}


def _book_entitlement(item: Item) -> dict:
    created = (item.added_at or dt.datetime.now(dt.UTC)).isoformat()
    return {
        "Accessibility": "Full",
        "ActivePeriod": {"From": created},
        "Created": created,
        "CrossRevisionId": item.uuid,
        "Id": item.uuid,
        "IsHiddenFromArchive": False,
        "IsLocked": False,
        "IsRemoved": False,
        "LastModified": (item.updated_at or dt.datetime.now(dt.UTC)).isoformat(),
        "OriginCategory": "Imported",
        "RevisionId": item.uuid,
        "Status": "Active",
    }


def _metadata(sync_token: str, item: Item) -> dict:
    settings = get_settings()
    base = settings.external_url.rstrip("/")
    authors = [a.name for a in item.authors]
    return {
        "Categories": ["00000000-0000-0000-0000-000000000001"],
        "ContributorRoles": [{"Name": name} for name in authors],
        "Contributors": authors,
        "CoverImageId": item.uuid,
        "CrossRevisionId": item.uuid,
        "CurrentDisplayPrice": {"CurrencyCode": "USD", "TotalAmount": 0},
        "CurrentLoveDisplayPrice": {"TotalAmount": 0},
        "Description": item.description or "",
        "DownloadUrls": [
            {
                "Format": "KEPUB" if settings.kobo_kepubify else "EPUB3",
                "Size": max((f.size_bytes for f in item.files if f.fmt == "epub"), default=0),
                "Url": f"{base}/kobo/{sync_token}/v1/download/{item.uuid}",
                "Platform": "Generic",
                "DrmType": "None",
            }
        ],
        "EntitlementId": item.uuid,
        "ExternalIds": [],
        "Genre": "00000000-0000-0000-0000-000000000001",
        "IsEligibleForKoboLove": False,
        "IsInternetArchive": False,
        "IsPreOrder": False,
        "IsSocialEnabled": True,
        "Language": item.language or "en",
        "PhoneticPronunciations": {},
        "PublicationDate": (item.published_at.isoformat() if item.published_at else None),
        "Publisher": {"Imprint": "", "Name": item.publisher or ""},
        "RevisionId": item.uuid,
        "Title": item.title,
        "WorkId": item.uuid,
    }


def _reading_state(item: Item, progress: ReadingProgress | None) -> dict:
    now = dt.datetime.now(dt.UTC).isoformat()
    status = "ReadyToRead"
    if progress is not None:
        status = {
            ReadStatus.READING: "Reading",
            ReadStatus.REREADING: "Reading",
            ReadStatus.ON_HOLD: "Reading",
            ReadStatus.FINISHED: "Finished",
            ReadStatus.SKIMMED: "Finished",
        }.get(progress.status, "ReadyToRead")
    return {
        "EntitlementId": item.uuid,
        "Created": now,
        "LastModified": now,
        "PriorityTimestamp": now,
        "StatusInfo": {"LastModified": now, "Status": status},
        "Statistics": {
            "LastModified": now,
            "SpentReadingMinutes": 0,
            "RemainingTimeMinutes": 0,
        },
        "CurrentBookmark": {
            "LastModified": now,
            "ProgressPercent": round(progress.percent) if progress else 0,
            "ContentSourceProgressPercent": round(progress.percent) if progress else 0,
            "Location": (
                {"Type": "KoboSpan", "Value": progress.locator, "Source": item.uuid}
                if progress and progress.locator
                else None
            ),
        },
    }


async def _by_uuid(session: AsyncSession, item_uuid: str, device: KoboDevice) -> Item:
    item = await session.scalar(
        select(Item)
        .where(Item.uuid == item_uuid)
        .options(
            selectinload(Item.credits).selectinload(ItemCredit.author), selectinload(Item.files)
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Unknown entitlement")
    from trove.api.access import check_item_async
    from trove.models import User

    owner = await session.get(User, device.user_id)
    if owner is None:
        raise HTTPException(status_code=404, detail="Unknown entitlement")
    try:
        await check_item_async(session, owner, item)
    except HTTPException:
        raise HTTPException(status_code=404, detail="Unknown entitlement") from None
    return item


async def _synced_item_ids(session: AsyncSession, device_id: int) -> list[int]:
    rows = await session.execute(
        select(KoboSyncState.item_id).where(KoboSyncState.device_id == device_id)
    )
    return [r[0] for r in rows.all()]
