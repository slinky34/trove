"""Requests for books, audiobooks and manga."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_admin, current_user
from trove.db import get_session, session_scope
from trove.models import MediaRequest, User
from trove.services import dispatch
from trove.services.errors import ServiceError

log = logging.getLogger(__name__)
router = APIRouter(tags=["requests"])

KINDS = ("book", "audiobook", "manga")


class RequestIn(BaseModel):
    kind: str = Field(pattern="^(book|audiobook|manga)$")
    title: str = Field(min_length=1, max_length=1024)
    creator: str | None = Field(default=None, max_length=512)
    cover_url: str | None = Field(default=None, max_length=2048)
    year: str | None = Field(default=None, max_length=8)
    source: str | None = Field(default=None, max_length=64)
    payload: dict[str, Any] | None = None
    user_note: str | None = Field(default=None, max_length=2000)


class Decision(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


def _out(r: MediaRequest, users: dict[int, str], in_library: bool = False) -> dict[str, Any]:
    return {
        "id": r.id,
        "kind": r.kind,
        "title": r.title,
        "creator": r.creator,
        "cover_url": r.cover_url,
        "year": r.year,
        "source": r.source,
        "status": r.status,
        "service": r.service,
        "note": r.note,
        "user_note": r.user_note,
        "user_id": r.user_id,
        "requested_by": users.get(r.user_id),
        "created_at": r.created_at,
        "updated_at": r.updated_at,
        # Set for admins on requests that wait for them: the library seems to have it already.
        "in_library": in_library,
    }


async def _names(session: AsyncSession) -> dict[int, str]:
    rows = await session.execute(select(User.id, User.display_name, User.username))
    return {i: d or u for i, d, u in rows.all()}


@router.get("/requests/search")
async def search(
    kind: str = Query(pattern="^(book|audiobook|manga)$"),
    q: str = Query(min_length=1, max_length=200),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_user),
) -> dict[str, Any]:
    try:
        return await dispatch.search(session, kind, q)
    except ServiceError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/requests/capabilities")
async def capabilities(
    session: AsyncSession = Depends(get_session), _: User = Depends(current_user)
):
    """Which request kinds can actually be fulfilled on this server."""
    return await dispatch.capabilities(session)


@router.get("/requests")
async def list_requests(
    status: str | None = None,
    kind: str | None = None,
    mine: bool = False,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    stmt = select(MediaRequest).order_by(MediaRequest.created_at.desc()).limit(500)
    if not user.is_admin or mine:
        stmt = stmt.where(MediaRequest.user_id == user.id)
    if status:
        stmt = stmt.where(MediaRequest.status == status)
    if kind:
        stmt = stmt.where(MediaRequest.kind == kind)
    names = await _names(session)
    rows = list((await session.execute(stmt)).scalars())
    here: set[int] = set()
    if user.is_admin:
        for r in [r for r in rows if r.status == "pending"][:50]:
            if await dispatch.in_library(session, r):
                here.add(r.id)
    return [_out(r, names, r.id in here) for r in rows]


async def _fulfil_in_background(request_id: int) -> None:
    async with session_scope() as session:
        req = await session.get(MediaRequest, request_id)
        if req is not None:
            await dispatch.fulfil(session, req)


@router.post("/requests", status_code=201)
async def create_request(
    payload: RequestIn,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    from trove.api.access import require

    require(user, "request")
    # Asking twice for the same thing is the most common duplicate.
    dup = await session.scalar(
        select(MediaRequest).where(
            MediaRequest.kind == payload.kind,
            MediaRequest.title == payload.title,
            MediaRequest.status.in_(("pending", "approved", "processing")),
        )
    )
    if dup is not None:
        raise HTTPException(409, f"Already requested ({dup.status})")
    req = MediaRequest(
        user_id=user.id,
        kind=payload.kind,
        title=payload.title,
        creator=payload.creator,
        cover_url=payload.cover_url,
        year=payload.year,
        source=payload.source,
        payload=json.dumps(payload.payload) if payload.payload else None,
        user_note=payload.user_note,
        status="approved" if (user.is_admin or user.auto_approve_requests) else "pending",
    )
    if req.status == "approved":
        req.decided_by = user.id
    session.add(req)
    await session.commit()
    if req.status == "approved":
        background.add_task(_fulfil_in_background, req.id)
    return _out(req, await _names(session))


@router.post("/requests/{request_id}/approve")
async def approve(
    request_id: int,
    background: BackgroundTasks,
    body: Decision | None = None,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(current_admin),
):
    from trove.sources import books

    req = await session.get(MediaRequest, request_id)
    if req is None:
        raise HTTPException(404)
    if books.is_busy(req.id):
        raise HTTPException(409, "Trove is still busy with it. Try again in a moment.")
    req.status = "approved"
    req.decided_by = admin.id
    if body and body.note:
        req.note = body.note
    await session.commit()
    background.add_task(_fulfil_in_background, req.id)
    return _out(req, await _names(session))


@router.post("/requests/{request_id}/decline")
async def decline(
    request_id: int,
    body: Decision | None = None,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(current_admin),
):
    req = await session.get(MediaRequest, request_id)
    if req is None:
        raise HTTPException(404)
    req.decided_by = admin.id
    await dispatch.cancel(session, req, "declined", (body.note if body else None) or "Declined")
    return _out(req, await _names(session))


@router.post("/requests/{request_id}/cancel")
async def cancel_request(
    request_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    """Stop it, also halfway through the download. When it had already finished, it comes
    back as available with a note that says so."""
    req = await session.get(MediaRequest, request_id)
    if req is None or (not user.is_admin and req.user_id != user.id):
        raise HTTPException(404, "Request not found")
    if req.status not in ("pending", "approved", "processing"):
        raise HTTPException(409, "There's nothing left to cancel")
    await dispatch.cancel(session, req)
    return _out(req, await _names(session))


@router.post("/requests/{request_id}/status")
async def set_status(
    request_id: int,
    body: dict[str, str],
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(current_admin),
):
    """Set by hand, e.g. available for something that's in the library already: nothing is downloaded."""
    req = await session.get(MediaRequest, request_id)
    if req is None:
        raise HTTPException(404)
    status = body.get("status")
    if status not in ("pending", "approved", "processing", "available", "failed", "declined", "canceled"):
        raise HTTPException(400, "Unknown status")
    if status == "available" and req.status != "available":
        req.note = "In your library"
        req.decided_by = admin.id
    req.status = status
    await session.commit()
    return _out(req, await _names(session))


@router.delete("/requests/{request_id}", status_code=204)
async def delete_request(
    request_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> None:
    req = await session.get(MediaRequest, request_id)
    if req is None:
        return
    if not user.is_admin and (req.user_id != user.id or req.status != "pending"):
        raise HTTPException(403, "You can only withdraw your own pending requests")
    if req.status in ("approved", "processing"):
        await dispatch.cancel(session, req)
    await session.delete(req)
    await session.commit()
