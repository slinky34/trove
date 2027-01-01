"""Which libraries are left off the home screen.

An admin sets what everyone starts with (`Library.show_on_home`). Each person can
choose differently for themselves, kept in their preferences as `home_libraries`
({library id: shown}). Leaving a library off Home hides nothing anywhere else.
"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import Library, User

KEY = "home_libraries"


def choices(user: User) -> dict[int, bool]:
    """What this person chose themselves, by library id."""
    try:
        data = json.loads(user.preferences or "{}").get(KEY)
        return {int(k): bool(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (AttributeError, TypeError, ValueError):
        return {}


def on_home(library: Library, chosen: dict[int, bool]) -> bool:
    return chosen.get(library.id, library.show_on_home)


async def left_off(session: AsyncSession, user: User) -> list[int]:
    """Ids of the libraries this person's home screen leaves out."""
    chosen = choices(user)
    rows = await session.execute(select(Library.id, Library.show_on_home))
    return [i for i, shown in rows.all() if not chosen.get(i, shown)]


async def forget(session: AsyncSession, library_id: int) -> None:
    """Drop everyone's choice about a deleted library: SQLite can give its id to the next one."""
    users = await session.execute(select(User).where(User.preferences.contains(KEY)))
    for user in users.scalars():
        chosen = choices(user)
        if chosen.pop(library_id, None) is not None:
            user.preferences = json.dumps({**json.loads(user.preferences), KEY: chosen})
