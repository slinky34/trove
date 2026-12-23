"""Signing in on a TV with a code: the TV shows it, and you approve it where you're signed in.

Codes live in memory for ten minutes. The TV collects its sign-in with a secret that never
shows on screen, so reading the code off the TV gets nobody in.
"""

from __future__ import annotations

import logging
import secrets
import time
from dataclasses import dataclass, field

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from trove import ratelimit
from trove.api.deps import current_session_user
from trove.api.v1.auth import _issue
from trove.db import get_session
from trove.models import User
from trove.schemas import TokenPair

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth/code", tags=["auth"])

LASTS = 600  # seconds
MOST = 100  # waiting at once
LETTERS = "BCDFGHJKLMNPQRSTVWXZ23456789"  # none that look alike, and no vowels to make words


@dataclass
class Waiting:
    name: str
    secret: str
    until: float = field(default_factory=lambda: time.monotonic() + LASTS)
    user_id: int | None = None
    refused: bool = False


_codes: dict[str, Waiting] = {}


def _tidy() -> None:
    now = time.monotonic()
    for code in [c for c, w in _codes.items() if w.until < now]:
        del _codes[code]


class CodeIn(BaseModel):
    name: str = Field("Apple TV", max_length=80)


class CodeOut(BaseModel):
    code: str
    secret: str
    expires_in: int


@router.post("", response_model=CodeOut, status_code=201)
async def new_code(body: CodeIn) -> CodeOut:
    _tidy()
    if len(_codes) >= MOST:
        raise HTTPException(429, "Too many devices are waiting to sign in. Try again in a few minutes.")
    while (code := "".join(secrets.choice(LETTERS) for _ in range(6))) in _codes:
        pass
    w = _codes[code] = Waiting(name=" ".join(body.name.split()) or "Apple TV", secret=secrets.token_urlsafe(32))
    return CodeOut(code=f"{code[:3]}-{code[3:]}", secret=w.secret, expires_in=LASTS)


class ClaimIn(BaseModel):
    secret: str = Field(max_length=100)


@router.post("/claim", response_model=TokenPair, responses={202: {"description": "Not approved yet"}})
async def claim(body: ClaimIn, session: AsyncSession = Depends(get_session)):
    """The TV asks every few seconds. Its sign-in is handed out once."""
    _tidy()
    code, w = next(((c, w) for c, w in _codes.items()
                    if secrets.compare_digest(w.secret.encode(), body.secret.encode())), (None, None))
    if w is None:
        raise HTTPException(410, "This code has run out. Ask for a new one.")
    if not w.refused and w.user_id is None:
        return Response(status_code=202)
    del _codes[code]
    user = None if w.refused else await session.get(User, w.user_id)
    if user is None or not user.is_active:
        raise HTTPException(403, "The sign-in was turned down.")
    return _issue(user)


def _find(code: str, request: Request, user: User) -> Waiting:
    _tidy()
    keys = (f"code:{user.id}",)
    ratelimit.check(*keys)
    w = _codes.get("".join(c for c in code.upper() if c.isalnum()))
    if w is None or w.user_id is not None or w.refused:
        ratelimit.failed(*keys)
        raise HTTPException(404, "There's no device waiting with that code. Check it, or get a new one on the TV.")
    return w


@router.get("/{code}")
async def look(code: str, request: Request, user: User = Depends(current_session_user)) -> dict:
    """What is asking, so you can check before you approve it."""
    return {"name": _find(code, request, user).name}


class DecisionIn(BaseModel):
    allow: bool


@router.post("/{code}", status_code=204)
async def decide(code: str, body: DecisionIn, request: Request, user: User = Depends(current_session_user)) -> None:
    w = _find(code, request, user)
    if body.allow:
        w.user_id = user.id
        log.info("%s signed in %s with a code", user.username, w.name)
    else:
        w.refused = True
