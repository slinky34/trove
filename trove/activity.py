"""In-memory registry of background work, for the Activity panel.

Database-backed work (library scans, manga follows, requests) is read from
the tables directly; this covers the rest: metadata fetching, Bookdrop imports,
podcast episode downloads, backups. Single-process, so a plain dict is enough.
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

_running: dict[int, dict[str, Any]] = {}
_recent: list[dict[str, Any]] = []
_ids = itertools.count(1)


@contextmanager
def task(kind: str, title: str, detail: str | None = None) -> Iterator[dict[str, Any]]:
    """`with activity.task("metadata", "Fetching metadata", "Books") as t: t["progress"] = (3, 10)`"""
    tid = next(_ids)
    entry: dict[str, Any] = {"id": tid, "kind": kind, "title": title, "detail": detail,
                             "started": time.time(), "progress": None}
    _running[tid] = entry
    ok = False
    try:
        yield entry
        ok = True
    finally:
        _running.pop(tid, None)
        entry["finished"] = time.time()
        entry["ok"] = ok
        _recent.insert(0, entry)
        del _recent[20:]


async def label(session, library_id: int | None, name: str | None) -> str | None:
    """What to call something in a task: admins see tasks, but not private libraries."""
    from trove.models import Library

    library = await session.get(Library, library_id) if library_id else None
    if library is not None and library.owner_id is not None and not library.shared:
        return "In a personal library"
    return name


class Cancelled(Exception):
    """Raised inside a task whose Cancel button was pressed."""


def cancel(task_id: int) -> bool:
    entry = _running.get(task_id)
    if entry is None or not entry.get("cancellable"):
        return False
    entry["cancelled"] = True
    return True


def check(entry: dict[str, Any] | None) -> None:
    """Call between steps of a long task; stops it if it was cancelled."""
    if entry is not None and entry.get("cancelled"):
        raise Cancelled()


def snapshot() -> dict[str, list[dict[str, Any]]]:
    now = time.time()
    return {
        "running": [dict(e) for e in _running.values()],
        "recent": [dict(e) for e in _recent if now - e.get("finished", now) < 1800],
    }
