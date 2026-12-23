"""Sign-up links: an admin makes one, and one person creates their account with it.

Only a hash of the link's secret is stored. A used link stops working, and stays on the
admin's list with the name of whoever signed up with it.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from trove import ratelimit
from trove.api.deps import current_admin
from trove.api.v1.auth import _issue, _register_lock
from trove.api.v1.users import USERNAME, UserPatch, apply_access, passwords_off
from trove.config import get_settings
from trove.db import get_session
from trove.models import Invite, User
from trove.schemas import TokenPair
from trove.security import hash_password

router = APIRouter(tags=["invites"])

GONE = "This link has expired or was already used. Ask for a new one."
ACCESS = ("library_ids", "permissions", "blocked_tags", "chapter_libraries", "auto_approve_requests")


class InviteCreate(BaseModel):
    note: str | None = Field(default=None, max_length=128)
    # An hour to a year.
    expires_in_hours: int = Field(default=7 * 24, ge=1, le=366 * 24)
    # What the new account may see and do, as in Users → Access. Never an admin.
    access: UserPatch = UserPatch()


class InviteOut(BaseModel):
    id: int
    note: str | None
    expires_at: dt.datetime
    # Who signed up with it, and whether that account is still there.
    used_by: str | None = None
    used_at: dt.datetime | None = None
    account_exists: bool = False


class InviteMade(InviteOut):
    # Shown once: the server can't show it again.
    url: str


class InviteToken(BaseModel):
    token: str = Field(min_length=1, max_length=128)


class InviteAccept(InviteToken):
    username: str = Field(min_length=2, max_length=64, pattern=USERNAME)
    password: str = Field(min_length=8, max_length=256)
    display_name: str | None = Field(default=None, max_length=128)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _utc(t: dt.datetime) -> dt.datetime:
    """SQLite gives times back without their zone; they're always UTC."""
    return t if t.tzinfo else t.replace(tzinfo=dt.UTC)


def _out(i: Invite) -> InviteOut:
    return InviteOut(id=i.id, note=i.note, expires_at=_utc(i.expires_at), used_by=i.used_by,
                     used_at=_utc(i.used_at) if i.used_at else None)


@router.get("/invites", response_model=list[InviteOut])
async def list_invites(session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)):
    """The links that still work, then the used ones with who signed up, newest first."""
    rows = await session.scalars(
        select(Invite).where(or_(Invite.used_at.is_not(None), Invite.expires_at > dt.datetime.now(dt.UTC)))
        .order_by(Invite.used_at.is_not(None), Invite.used_at.desc(), Invite.expires_at))
    out = [_out(i) for i in rows]
    there = set(await session.scalars(select(User.username)))
    for i in out:
        i.account_exists = i.used_by in there
    return out


@router.post("/invites", response_model=InviteMade, status_code=201)
async def create_invite(payload: InviteCreate, session: AsyncSession = Depends(get_session),
                        _: User = Depends(current_admin)):
    if passwords_off():
        raise HTTPException(400, "Only single sign-on is allowed here, so a link can't make an account.")
    now = dt.datetime.now(dt.UTC)
    await session.execute(delete(Invite).where(Invite.expires_at <= now, Invite.used_at.is_(None)))
    token = secrets.token_urlsafe(32)
    invite = Invite(token_hash=_hash(token), note=(payload.note or "").strip() or None,
                    expires_at=now + dt.timedelta(hours=payload.expires_in_hours),
                    access=payload.access.model_dump_json(include=set(ACCESS), exclude_unset=True))
    session.add(invite)
    await session.commit()
    # After the #, so the secret stays out of server and proxy logs.
    return InviteMade(**_out(invite).model_dump(),
                      url=f"{get_settings().external_url.rstrip('/')}/#/invite/{token}")


@router.delete("/invites/{invite_id}", status_code=204)
async def delete_invite(invite_id: int, session: AsyncSession = Depends(get_session),
                        _: User = Depends(current_admin)) -> None:
    await session.execute(delete(Invite).where(Invite.id == invite_id))
    await session.commit()


async def _open(session: AsyncSession, token: str, request: Request) -> Invite:
    ip = ratelimit.client_ip(request)
    ratelimit.check(ip)
    invite = await session.scalar(select(Invite).where(Invite.token_hash == _hash(token)))
    if invite is None or invite.used_at is not None or _utc(invite.expires_at) <= dt.datetime.now(dt.UTC):
        ratelimit.failed(ip)
        raise HTTPException(410, GONE)
    return invite


@router.post("/auth/invite/check", response_model=InviteOut)
async def check_invite(payload: InviteToken, request: Request, session: AsyncSession = Depends(get_session)):
    """Public: does this link still work, and until when?"""
    out = _out(await _open(session, payload.token, request))
    out.note = None  # the admin's own reminder
    return out


@router.post("/auth/invite/accept", response_model=TokenPair, status_code=201)
async def accept_invite(payload: InviteAccept, request: Request,
                        session: AsyncSession = Depends(get_session)) -> TokenPair:
    async with _register_lock:
        invite = await _open(session, payload.token, request)
        if passwords_off():
            raise HTTPException(403, "Sign in with single sign-on")
        if await session.scalar(select(User.id).where(func.lower(User.username) == payload.username.lower())):
            raise HTTPException(409, "That username is taken")
        access = invite.access
        # Whoever marks it used gets to use it, also with several server processes.
        now = dt.datetime.now(dt.UTC)
        if (await session.execute(update(Invite).where(Invite.id == invite.id, Invite.used_at.is_(None))
                                  .values(used_at=now, used_by=payload.username))).rowcount != 1:
            raise HTTPException(410, GONE)
        user = User(username=payload.username, display_name=(payload.display_name or "").strip() or None,
                    password_hash=hash_password(payload.password))
        apply_access(user, UserPatch.model_validate_json(access or "{}"))
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return _issue(user)
