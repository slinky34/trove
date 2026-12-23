"""Watching folders must never hold up the server."""

import asyncio
import time

from trove import watcher


async def _next(found):
    while not (changes := await anext(found)):
        pass
    return changes


async def test_a_change_is_seen_and_nothing_waits(tmp_path):
    (tmp_path / "Series").mkdir()
    worst = 0.0

    async def beat():
        nonlocal worst
        while True:
            t = time.monotonic()
            await asyncio.sleep(0.01)
            worst = max(worst, time.monotonic() - t)

    beating = asyncio.create_task(beat())
    found = watcher._changes([str(tmp_path)], False)
    try:
        assert await asyncio.wait_for(anext(found), 30) == []  # it has started
        (tmp_path / "Series" / "Chapter 1.cbz").write_bytes(b"x")
        assert any(p.endswith("Series/Chapter 1.cbz") for p in await asyncio.wait_for(_next(found), 30))
    finally:
        beating.cancel()
        await found.aclose()
    assert worst < 1


async def test_it_starts_over_only_when_the_libraries_change(monkeypatch):
    libs, started = [{"/a": 1}, {"/a": 1}, {"/a": 1}, {"/a": 1, "/b": 2}], []

    async def libraries():
        return libs.pop(0) if len(libs) > 1 else libs[0]

    async def changes(paths, polling):
        started.append(paths)
        while True:
            await asyncio.sleep(0)
            yield []

    monkeypatch.setattr(watcher, "_libraries", libraries)
    monkeypatch.setattr(watcher, "_changes", changes)
    monkeypatch.setattr(watcher, "START_SECONDS", 0)
    monkeypatch.setattr(watcher, "RELOAD_SECONDS", 0.05)
    task = asyncio.create_task(watcher.watch_forever())
    async with asyncio.timeout(120):
        while len(started) < 2:
            await asyncio.sleep(0.01)
    await asyncio.sleep(0.3)  # and then it stays with those
    task.cancel()
    assert started == [["/a"], ["/a", "/b"]]


async def test_a_process_that_ends_is_reported(tmp_path):
    found = watcher._changes([str(tmp_path / "gone")], False)
    try:
        await asyncio.wait_for(_next(found), 30)
    except RuntimeError as exc:
        assert "ended" in str(exc)
    else:
        raise AssertionError("should have failed")
