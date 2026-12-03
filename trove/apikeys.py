"""Personal API keys: how third-party apps sign in without the account password."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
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


def sync_digest(md5_hex: str) -> str:
    return hashlib.sha256(md5_hex.strip().lower().encode()).hexdigest()


async def create(session: AsyncSession, user: User, name: str, expires_days: int | None = None,
                 read_only: bool = False, library_ids: list[int] | None = None) -> tuple[ApiKey, str]:
    """Make a key for `user`. Returns the row and the key (shown once)."""
    key = generate()
    row = ApiKey(
        user_id=user.id,
        name=name.strip()[:100] or "API key",
        prefix=key[: len(PREFIX) + 6],
        key_hash=digest(key),
        sync_digest=sync_digest(hashlib.md5(key.encode()).hexdigest()),  # noqa: S324 - KOReader's protocol
        expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(days=expires_days) if expires_days else None,
        read_only=read_only,
        library_ids=json.dumps(sorted(set(library_ids))) if library_ids else None,
    )
    session.add(row)
    await session.flush()
    return row, key


async def user_for_sync(session: AsyncSession, username: str, md5_hex: str) -> User | None:
    """KOReader sync login with an API key as the password: the username is the
    Trove username (or sync username) and the key's owner must match."""
    rows = await session.execute(select(ApiKey).where(ApiKey.sync_digest == sync_digest(md5_hex),
                                                      ApiKey.read_only.is_(False)))
    now = dt.datetime.now(dt.UTC)
    for row in rows.scalars():
        exp = row.expires_at
        if exp is not None and (exp if exp.tzinfo else exp.replace(tzinfo=dt.UTC)) < now:
            continue
        user = await session.get(User, row.user_id)
        if user is None or not user.is_active:
            continue
        if username.lower() in {user.username.lower(), (user.kosync_username or "").lower()}:
            return user
    return None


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
    # The key's scope rides along on this request's user object (never saved).
    user._key_read_only = bool(row.read_only)
    user._key_libraries = scope_libraries(row)
    last = row.last_used_at
    if last is None or now - (last if last.tzinfo else last.replace(tzinfo=dt.UTC)) > dt.timedelta(minutes=5):
        row.last_used_at = now
        await session.commit()
    return user


def scope_libraries(row: ApiKey) -> list[int] | None:
    if not row.library_ids:
        return None
    try:
        ids = json.loads(row.library_ids)
    except (TypeError, ValueError):
        return None
    return [int(i) for i in ids] if isinstance(ids, list) and ids else None
