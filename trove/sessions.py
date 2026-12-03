"""Listening and reading sessions: one row per sitting, per device.

Progress saves arrive every few seconds to minutes while someone reads or
listens. Saves close together (and from the same device) extend the current
session; a longer gap starts a new one.
"""

from __future__ import annotations

import datetime as dt
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import ListeningSession

GAP = dt.timedelta(minutes=10)


def device_label(user_agent: str | None, explicit: str | None = None) -> str:
    """A short name for the device: "KOReader (Kobo Libra)", "Safari on iPhone"…"""
    if explicit:
        return explicit[:64]
    ua = user_agent or ""
    if "KOReader" in ua or "Trove-KOReader" in ua:
        return "KOReader"
    if "Kobo" in ua:
        return "Kobo"
    os_name = next((name for pat, name in (
        (r"iPhone", "iPhone"), (r"iPad", "iPad"), (r"Android", "Android"), (r"Macintosh|Mac OS X", "Mac"),
        (r"Windows", "Windows"), (r"CrOS", "Chromebook"), (r"Linux", "Linux"),
    ) if re.search(pat, ua)), None)
    browser = next((name for pat, name in (
        (r"Edg/", "Edge"), (r"Firefox/", "Firefox"), (r"Chrome/", "Chrome"), (r"Safari/", "Safari"),
    ) if re.search(pat, ua)), None)
    if browser and os_name:
        return f"{browser} on {os_name}"
    return (browser or os_name or "Unknown")[:64]


def _aware(d: dt.datetime) -> dt.datetime:
    return d if d.tzinfo else d.replace(tzinfo=dt.UTC)


async def record(session: AsyncSession, user_id: int, item_id: int, device: str,
                 position: float | None, now: dt.datetime | None = None) -> ListeningSession:
    now = now or dt.datetime.now(dt.UTC)
    last = await session.scalar(
        select(ListeningSession)
        .where(ListeningSession.user_id == user_id, ListeningSession.item_id == item_id)
        .order_by(ListeningSession.ended_at.desc())
        .limit(1)
    )
    if last is not None and last.device == device and now - _aware(last.ended_at) <= GAP:
        last.seconds = (last.seconds or 0) + max(0.0, (now - _aware(last.ended_at)).total_seconds())
        last.ended_at = now
        if position is not None:
            last.end_position = position
        return last
    row = ListeningSession(user_id=user_id, item_id=item_id, device=device, started_at=now, ended_at=now,
                           seconds=0.0, start_position=position, end_position=position)
    session.add(row)
    return row
