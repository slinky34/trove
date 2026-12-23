"""A phone or computer as the remote for Trove on a TV.

The TV says what it's playing and waits here for commands; the others see that and send them.
Only devices signed in to the same account meet. Nothing is stored: it's all in memory, and the
server is one process.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_user
from trove.db import get_session
from trove.models import Track, User

router = APIRouter(prefix="/remote", tags=["remote"])

GONE = 45  # seconds without a word from a TV
STALE = 15  # an unheard command is dropped rather than carried out late
MOST_SCREENS = 10


class Playing(BaseModel):
    kind: Literal["none", "audio", "song", "comic"] = "none"
    title: str = Field("", max_length=500)
    subtitle: str = Field("", max_length=500)
    chapter: str = Field("", max_length=500)
    item_id: int | None = None
    album_id: int | None = None
    cover: str | None = Field(None, max_length=100)
    playing: bool = False
    position: float = 0
    duration: float = 0
    rate: float = 1
    page: int | None = None
    pages: int | None = None


class ScreenIn(BaseModel):
    name: str = Field("Apple TV", max_length=80)
    now: Playing = Playing()


class CommandIn(BaseModel):
    do: Literal["open", "songs", "toggle", "play", "pause", "seek", "skip", "next", "previous", "rate", "close"]
    value: float | None = None
    item_id: int | None = None
    song_ids: list[int] | None = Field(None, max_length=500)


@dataclass
class Screen:
    name: str
    now: Playing
    at: float  # when `now` was true
    seen: float = field(default_factory=time.monotonic)
    waiting: int = 0
    commands: list[tuple[float, dict]] = field(default_factory=list)
    last: int = 0


@dataclass
class Room:
    """One account's TVs."""

    screens: dict[str, Screen] = field(default_factory=dict)
    version: int = field(default_factory=lambda: int(time.time() * 1000))
    # Set, and replaced, whenever something changes.
    change: asyncio.Event = field(default_factory=asyncio.Event)

    def changed(self, visible: bool = True) -> None:
        if visible:
            self.version += 1
        self.change.set()
        self.change = asyncio.Event()

    def tidy(self) -> None:
        now = time.monotonic()
        gone = [k for k, s in self.screens.items() if not s.waiting and now - s.seen > GONE]
        for k in gone:
            del self.screens[k]
        if gone:
            self.changed()


_rooms: dict[int, Room] = defaultdict(Room)
ScreenId = Path(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


async def _until(room: Room, ready, wait: float) -> None:
    end = time.monotonic() + wait
    while not ready() and (left := end - time.monotonic()) > 0:
        change = room.change
        try:
            # Wakes now and then to notice a TV that has gone.
            await asyncio.wait_for(change.wait(), min(left, 10))
        except TimeoutError:
            room.tidy()


@router.put("/screens/{screen_id}", status_code=204)
async def here(body: ScreenIn, screen_id: str = ScreenId, user: User = Depends(current_user)) -> None:
    """The TV: I'm here, and this is on."""
    room = _rooms[user.id]
    room.tidy()
    s = room.screens.get(screen_id)
    now = time.monotonic()
    if s is None:
        if len(room.screens) >= MOST_SCREENS:
            raise HTTPException(429, "Too many TVs are signed in to this account.")
        room.screens[screen_id] = Screen(name=body.name, now=body.now, at=now)
    else:
        s.name, s.now, s.at, s.seen = body.name, body.now, now, now
    room.changed()


@router.delete("/screens/{screen_id}", status_code=204)
async def leave(screen_id: str = ScreenId, user: User = Depends(current_user)) -> None:
    room = _rooms[user.id]
    if room.screens.pop(screen_id, None):
        room.changed()


@router.get("/screens/{screen_id}/commands")
async def commands(screen_id: str = ScreenId, after: int = Query(0, ge=0), wait: float = Query(20, ge=0, le=25),
                   session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    """The TV waits here. `after` is the last command it carried out, so one lost on the way is sent again."""
    room, uid = _rooms[user.id], user.id
    await session.close()  # don't keep a database connection while waiting
    s = room.screens.get(screen_id)
    if s is None:
        raise HTTPException(404, "Say what's on first")
    s.commands = [c for c in s.commands if c[1]["id"] > after]

    def fresh() -> list[dict]:
        s.commands = [c for c in s.commands if time.monotonic() - c[0] < STALE]
        return [c[1] for c in s.commands]

    s.waiting += 1
    try:
        await _until(room, lambda: fresh() or _rooms[uid].screens.get(screen_id) is not s, wait)
    finally:
        s.waiting -= 1
        s.seen = time.monotonic()
    return {"commands": fresh()}


@router.get("/screens")
async def screens(since: int = Query(0, ge=0), wait: float = Query(0, ge=0, le=25),
                  session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    """The remote: the TVs that are on, as soon as something about them differs from version `since`."""
    room = _rooms[user.id]
    await session.close()
    room.tidy()
    await _until(room, lambda: room.version != since, wait)
    now = time.monotonic()
    out = []
    for k, s in room.screens.items():
        playing = s.now.model_dump()
        if s.now.playing and s.now.kind in ("audio", "song"):
            # Where it has got to since the TV last said.
            at = s.now.position + (now - s.at) * (s.now.rate if s.now.kind == "audio" else 1)
            playing["position"] = min(at, s.now.duration) if s.now.duration else at
        out.append({"id": k, "name": s.name, "now": playing})
    return {"version": room.version, "screens": out}


@router.post("/screens/{screen_id}/commands", status_code=202)
async def send(body: CommandIn, screen_id: str = ScreenId, session: AsyncSession = Depends(get_session),
               user: User = Depends(current_user)) -> dict:
    from trove.api.v1.music import _here, _tracks

    room = _rooms[user.id]
    room.tidy()
    command: dict = {"do": body.do, "value": body.value, "item_id": body.item_id}
    if body.do == "open" and body.item_id is None or body.do == "songs" and not body.song_ids:
        raise HTTPException(422, "Say what to play")
    if body.do in ("seek", "skip", "rate") and body.value is None:
        raise HTTPException(422, "A value is needed")
    if body.do == "songs":
        # The songs themselves, checked against what this account may play.
        found = {t.id: t for t in await session.scalars(select(Track).where(Track.id.in_(body.song_ids), _here(user)))}
        rows = [found[i] for i in body.song_ids if i in found]
        if not rows:
            raise HTTPException(404, "Those songs aren't there any more")
        start = body.song_ids[int(body.value)] if body.value and 0 <= body.value < len(body.song_ids) else rows[0].id
        command["songs"] = await _tracks(session, user, rows)
        command["value"] = next((i for i, t in enumerate(rows) if t.id == start), 0)
    s = room.screens.get(screen_id)
    if s is None:
        raise HTTPException(404, "That TV isn't there any more. Open Trove on it.")
    # Counts on from the clock, so a restarted server never hands out an id the TV has had.
    s.last = command["id"] = max(s.last + 1, int(time.time() * 1000))
    s.commands = [*s.commands, (time.monotonic(), command)][-30:]
    room.changed(visible=False)
    return {"id": command["id"]}
