"""What each person chose about libraries: which ones Home shows, and how their pages open.

An admin sets what everyone starts with (`Library.show_on_home`). Each person can
choose differently for themselves, kept in their preferences as `home_libraries`
({library id: shown}). Leaving a library off Home hides nothing anywhere else.

`library_views` is how each library's page was last shown: {library id: {"view", "sort", …}}.
"""

from __future__ import annotations

import json

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import Library, User

KEY = "home_libraries"
VIEWS = "library_views"


def choices(user: User) -> dict[int, bool]:
    """What this person chose themselves, by library id."""
    try:
        data = json.loads(user.preferences or "{}").get(KEY)
        return {int(k): bool(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (AttributeError, TypeError, ValueError):
        return {}


def views(user: User) -> dict[str, dict[str, str]]:
    """How this person left each library's page, by library id (as text, like the saved JSON)."""
    try:
        data = json.loads(user.preferences or "{}").get(VIEWS)
    except (AttributeError, TypeError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def on_home(library: Library, chosen: dict[int, bool]) -> bool:
    return chosen.get(library.id, library.show_on_home)


async def left_off(session: AsyncSession, user: User) -> list[int]:
    """Ids of the libraries this person's home screen leaves out."""
    chosen = choices(user)
    rows = await session.execute(select(Library.id, Library.show_on_home))
    return [i for i, shown in rows.all() if not chosen.get(i, shown)]


async def forget(session: AsyncSession, library_id: int) -> None:
    """Drop everyone's choices about a deleted library: SQLite can give its id to the next one."""
    users = await session.execute(
        select(User).where(or_(User.preferences.contains(KEY), User.preferences.contains(VIEWS))))
    for user in users.scalars():
        chosen, seen = choices(user), views(user)
        here = chosen.pop(library_id, None) is not None
        if seen.pop(str(library_id), None) is not None or here:
            user.preferences = json.dumps({**json.loads(user.preferences), KEY: chosen, VIEWS: seen})
