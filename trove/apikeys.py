"""Personal API keys: how third-party apps sign in without the account password."""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import ApiKey, User

PREFIX = "trove_"


def is_key(value: str | None) -> bool:
    return bool(value) and value.startswith(PREFIX) and len(value) > 20


def digest(key: str) -> str:
    # Keys carry 256 random bits, so a plain SHA-256 is enough (no password
    # hashing needed) and lets a request find its key with one indexed lookup.
    return hashlib.sha256(key.encode()).hexdigest()


def generate() -> str:
    return PREFIX + secrets.token_urlsafe(32)


async def user_for(session: AsyncSession, key: str | None) -> User | None:
    """The active user a key belongs to, or None (unknown, expired, revoked)."""
    if not is_key(key):
        return None
    row = await session.scalar(select(ApiKey).where(ApiKey.key_hash == digest(key)))
    if row is None:
        return None
    now = dt.datetime.now(dt.UTC)
    expires = row.expires_at
    if expires is not None and (expires if expires.tzinfo else expires.replace(tzinfo=dt.UTC)) < now:
        return None
    user = await session.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    last = row.last_used_at
    if last is None or now - (last if last.tzinfo else last.replace(tzinfo=dt.UTC)) > dt.timedelta(minutes=5):
        row.last_used_at = now
        await session.commit()
    return user
