"""Per-user library access, permissions and content restrictions
(Kavita / Audiobookshelf style).

Admins see every server library. Other users see the libraries listed on their account
(or all, when none are listed), minus items carrying any of their blocked tags
(e.g. "Adult", "Mature", "Hentai": Kavita's age-rating idea using Trove's genres
and tags), and can be denied downloading, uploading or requesting.

Stored on the user row as JSON: `library_ids` = [ids]; `permissions` =
{"download": bool, "upload": bool, "request": bool, "blocked_tags": [names]}.

Personal libraries (`Library.owner_id`) are seen only by their owner until shared,
and that includes admins. `bind_viewer` runs wherever a request learns who its user
is. It notes which libraries are hidden from them on the user, for the checks below,
and on the request's database session, where `_hide_private` leaves those libraries'
rows out of every ORM query. So an endpoint that forgets to check can't leak them.
Background jobs open sessions of their own and see everything.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, event, exists, func, select
from sqlalchemy.orm import Session, with_loader_criteria

from trove.models import (
    Album,
    Item,
    ItemCredit,
    Library,
    MediaFile,
    MusicArtist,
    ScanJob,
    Series,
    Tag,
    Track,
    User,
)
from trove.models.catalog import item_tags

# What a new (non-admin) account may do unless an admin changes it. Grouped in
# the Access dialog: library & books, requests, devices & access, integrations.
DEFAULT_PERMS = {
    "download": True, "upload": False, "upload_chapters": False, "edit_metadata": False,
    "request": True,
    # Make libraries of their own and upload to them.
    "own_libraries": True,
    "kobo": True, "koreader": True, "opds": True, "api_keys": True,
    "tracking": True, "send_email": True,
}


def _perm_json(user: User) -> dict[str, Any]:
    try:
        data = json.loads(user.permissions or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


INCLUDE_PRIVATE = {"include_private": True}


async def bind_viewer(session, user: User) -> User:
    """Hide other people's private libraries from this user for the whole request."""
    rows = (await session.execute(
        select(Library.id, Library.owner_id, Library.shared).where(Library.owner_id.is_not(None)),
        execution_options=INCLUDE_PRIVATE,
    )).all()
    user._hidden_libraries = [i for i, owner, shared in rows if owner != user.id and not shared]
    user._own_libraries = [i for i, owner, _ in rows if owner == user.id]
    session.info["hidden_libraries"] = tuple(user._hidden_libraries)
    return user


@event.listens_for(Session, "do_orm_execute")
def _hide_private(state) -> None:
    hidden = state.session.info.get("hidden_libraries")
    if (not hidden or not state.is_select or state.is_column_load or state.is_relationship_load
            or state.execution_options.get("include_private")):
        return
    # The table, not the mapped class: this subquery must not be filtered itself.
    items = Item.__table__
    private_items = select(items.c.id).where(items.c.library_id.in_(hidden))
    state.statement = state.statement.options(
        with_loader_criteria(Library, Library.id.not_in(hidden), include_aliases=True),
        with_loader_criteria(Item, Item.library_id.not_in(hidden), include_aliases=True),
        with_loader_criteria(Series, Series.library_id.not_in(hidden), include_aliases=True),
        with_loader_criteria(ScanJob, ScanJob.library_id.not_in(hidden), include_aliases=True),
        with_loader_criteria(MediaFile, MediaFile.item_id.not_in(private_items), include_aliases=True),
        with_loader_criteria(Track, Track.library_id.not_in(hidden), include_aliases=True),
        with_loader_criteria(Album, Album.library_id.not_in(hidden), include_aliases=True),
        with_loader_criteria(MusicArtist, MusicArtist.library_id.not_in(hidden), include_aliases=True),
        with_loader_criteria(ItemCredit, ItemCredit.item_id.not_in(private_items), include_aliases=True),
    )


def owns_library(user: User, library_id: int | None) -> bool:
    return library_id is not None and library_id in getattr(user, "_own_libraries", ())


def allowed_libraries(user: User) -> list[int] | None:
    """Library ids the user may see, or None for all of them (all that aren't someone
    else's private library, which the request's session never returns). An API key
    limited to some libraries narrows this further."""
    key_ids = getattr(user, "_key_libraries", None)
    base = _user_libraries(user)
    if key_ids is None:
        return base
    return key_ids if base is None else [i for i in key_ids if i in base]


def _user_libraries(user: User) -> list[int] | None:
    if user.is_admin or not user.library_ids:
        return None
    try:
        ids = json.loads(user.library_ids)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(ids, list) or not ids:
        return None
    # Always their own as well. Someone else's shared library only when an admin
    # listed it: an account limited to some libraries stays limited to them.
    return list(dict.fromkeys([*(int(i) for i in ids), *getattr(user, "_own_libraries", ())]))


def blocked_tags(user: User) -> list[str]:
    if user.is_admin:
        return []
    tags = _perm_json(user).get("blocked_tags") or []
    return sorted({str(t).strip().lower() for t in tags if str(t).strip()}) if isinstance(tags, list) else []


def permissions(user: User) -> dict[str, bool]:
    if user.is_admin:
        return {k: True for k in DEFAULT_PERMS}
    perms = dict(DEFAULT_PERMS)
    perms.update({k: bool(v) for k, v in _perm_json(user).items() if k in perms})
    return perms


def _not_blocked(tags: list[str]):
    return ~exists(
        select(item_tags.c.item_id)
        .join(Tag, Tag.id == item_tags.c.tag_id)
        .where(item_tags.c.item_id == Item.id, func.lower(Tag.name).in_(tags))
    )


def library_condition(user: User):
    """SQL condition limiting Items to what the user may see. Holds without
    `bind_viewer` too, so background work for a user can rely on it."""
    libs = Library.__table__
    conds = [Item.library_id.not_in(select(libs.c.id).where(
        libs.c.owner_id.is_not(None), libs.c.owner_id != user.id, libs.c.shared.is_(False)))]
    ids = allowed_libraries(user)
    if ids is not None:
        conds.append(Item.library_id.in_(ids or [-1]))
    tags = blocked_tags(user)
    if tags:
        conds.append(_not_blocked(tags))
    return conds[0] if len(conds) == 1 else and_(*conds)


def music_condition(user: User, table):
    """The same limit for Track, Album or MusicArtist, which have a library but no tags."""
    libs = Library.__table__
    conds = [table.library_id.not_in(select(libs.c.id).where(
        libs.c.owner_id.is_not(None), libs.c.owner_id != user.id, libs.c.shared.is_(False)))]
    ids = allowed_libraries(user)
    if ids is not None:
        conds.append(table.library_id.in_(ids or [-1]))
    return and_(*conds)


def check_item(user: User, item: Item | None) -> Item:
    """Library check only (no database access). Prefer `check_item_async`."""
    if item is None:
        raise HTTPException(404, "Item not found")
    ids = allowed_libraries(user)
    if ids is not None and item.library_id not in ids:
        raise HTTPException(404, "Item not found")
    if item.library_id in getattr(user, "_hidden_libraries", ()):
        raise HTTPException(404, "Item not found")
    return item


async def check_item_async(session, user: User, item: Item | None) -> Item:
    """Library check plus blocked tags."""
    if not hasattr(user, "_hidden_libraries"):
        await bind_viewer(session, user)
    check_item(user, item)
    tags = blocked_tags(user)
    if tags:
        hit = await session.scalar(
            select(func.count())
            .select_from(item_tags)
            .join(Tag, Tag.id == item_tags.c.tag_id)
            .where(item_tags.c.item_id == item.id, func.lower(Tag.name).in_(tags))
        )
        if hit:
            raise HTTPException(404, "Item not found")
    return item


def require(user: User, perm: str) -> None:
    if not permissions(user).get(perm):
        raise HTTPException(403, f"Your account isn't allowed to {perm}")


def chapter_upload_libraries(user: User) -> list[int] | None:
    """Libraries a user may upload chapters into ([] = only by "everyone may"
    setting, None = every library they can see)."""
    ids = _perm_json(user).get("chapter_libraries")
    if isinstance(ids, list) and ids:
        return [int(i) for i in ids]
    return None


def can_upload_chapters(user: User, library_id: int, everyone: bool = False) -> bool:
    """Admins always; otherwise the user needs the "Upload chapters" permission
    (or the server-wide "everyone can upload chapters" setting), must see the
    library, and, if their uploads are limited to some libraries, it must be one."""
    if user.is_admin:
        return True
    if owns_library(user, library_id):
        return permissions(user)["own_libraries"]
    visible = allowed_libraries(user)
    if visible is not None and library_id not in visible:
        return False
    if permissions(user).get("upload_chapters"):
        only = chapter_upload_libraries(user)
        return only is None or library_id in only
    return everyone
