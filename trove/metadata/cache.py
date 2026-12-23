"""Database-backed response cache for metadata providers.

Negative results are cached too (payload NULL). Repeatedly asking a provider about
a book it does not have is the single easiest way to burn a daily quota, and a
large library always contains a long tail of unmatched files.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.config import get_settings
from trove.models import MetadataCache

# Misses expire sooner than hits: a book missing from the provider today may be
# added next week, and we do not want it invisible for a month.
NEGATIVE_TTL_DAYS = 7
_MISS = object()


def make_key(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts)
    if len(raw) <= 500:
        return raw
    return hashlib.sha256(raw.encode()).hexdigest()


async def _row(session: AsyncSession, provider: str, key: str) -> MetadataCache | None:
    """Answers are saved with the caller's commit, not one by one: a flush here would hold
    SQLite's only writer while the next provider is asked. So look among the unsaved too."""
    for row in session.new:
        if isinstance(row, MetadataCache) and (row.provider, row.cache_key) == (provider, key):
            return row
    return await session.scalar(
        select(MetadataCache).where(
            MetadataCache.provider == provider, MetadataCache.cache_key == key
        )
    )


async def get(session: AsyncSession, provider: str, key: str) -> Any | None | object:
    """Returns the cached value, None for a cached negative, or _MISS if absent."""
    row = await _row(session, provider, key)
    if row is None:
        return _MISS
    if _aware(row.expires_at) <= _now():
        return _MISS  # put() writes over it, or purge_expired() removes it
    if row.payload is None:
        return None
    try:
        return json.loads(row.payload)
    except json.JSONDecodeError:
        return _MISS


async def put(
    session: AsyncSession, provider: str, key: str, value: Any | None, ttl_days: int | None = None
) -> None:
    settings = get_settings()
    if ttl_days is None:
        ttl_days = settings.metadata_cache_ttl_days if value is not None else NEGATIVE_TTL_DAYS
    now = _now()
    row = await _row(session, provider, key)
    payload = json.dumps(value) if value is not None else None
    if row is None:
        row = MetadataCache(provider=provider, cache_key=key)
    row.payload = payload
    row.fetched_at = now
    row.expires_at = now + dt.timedelta(days=ttl_days)
    session.add(row)


async def purge_expired(session: AsyncSession) -> int:
    # Compared in the database, where the stored value and now() are both UTC.
    result = await session.execute(delete(MetadataCache).where(MetadataCache.expires_at <= _now()))
    return result.rowcount or 0


def is_miss(value: Any) -> bool:
    return value is _MISS


MISS = _MISS


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _aware(value: dt.datetime) -> dt.datetime:
    """SQLite has no native timestamptz, so SQLAlchemy hands back naive datetimes
    even for DateTime(timezone=True). Everything stored is UTC, so label it."""
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.UTC)
    return value
