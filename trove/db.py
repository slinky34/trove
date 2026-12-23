"""Async SQLAlchemy engine/session wiring, shared by the API and the workers."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from trove.config import get_settings

log = logging.getLogger(__name__)
SLOW_WRITE = 5  # seconds

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        kwargs: dict = {"echo": False, "pool_pre_ping": True}
        if settings.is_sqlite:
            # SQLite needs a shared connection across the async pool; the scanner and
            # the API write concurrently, so WAL + a busy timeout are not optional.
            kwargs["connect_args"] = {"timeout": 30}
        _engine = create_async_engine(settings.sqlalchemy_url, **kwargs)
        if settings.is_sqlite:
            _apply_sqlite_pragmas(_engine)
            _name_slow_writers(_engine)
    return _engine


def _apply_sqlite_pragmas(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "connect")
    def _set_pragmas(dbapi_conn, _record):  # noqa: ANN001
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()


def _name_slow_writers(engine: AsyncEngine) -> None:
    """SQLite has one writer. Whoever holds it too long makes others fail with "database is
    locked", and their error doesn't say who it was. This does."""

    @event.listens_for(engine.sync_engine, "after_cursor_execute")
    def _began(conn, _cursor, statement, _params, _context, _many):  # noqa: ANN001
        if "writing" not in conn.info and statement.lstrip()[:6].upper() in ("INSERT", "UPDATE", "DELETE"):
            conn.info["writing"] = (time.monotonic(), " ".join(statement.split())[:80])

    def _ended(conn) -> None:  # noqa: ANN001
        since, statement = conn.info.pop("writing", (None, ""))
        if since is not None and (held := time.monotonic() - since) >= SLOW_WRITE:
            log.warning("the database was held for %.0fs by a change that began: %s", held, statement)

    event.listen(engine.sync_engine, "commit", _ended)
    event.listen(engine.sync_engine, "rollback", _ended)


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(get_engine(), expire_on_commit=False, autoflush=False)
    return _sessionmaker


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, rolled back on error."""
    async with get_sessionmaker()() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """For background work that has no request to hang a dependency off."""
    async with get_sessionmaker()() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None
