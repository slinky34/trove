"""Per-user library access, permissions and content restrictions
(Kavita / Audiobookshelf style).

Admins see everything. Other users see the libraries listed on their account
(or all, when none are listed), minus items carrying any of their blocked tags
(e.g. "Adult", "Mature", "Hentai": Kavita's age-rating idea using Trove's genres
and tags), and can be denied downloading, uploading or requesting.

Stored on the user row as JSON: `library_ids` = [ids]; `permissions` =
{"download": bool, "upload": bool, "request": bool, "blocked_tags": [names]}.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, exists, func, select

from trove.models import Item, Tag, User
from trove.models.catalog import item_tags

# What a new (non-admin) account may do unless an admin changes it. Grouped in
# the Access dialog: library & books, requests, devices & access, integrations.
DEFAULT_PERMS = {
    "download": True, "upload": False, "upload_chapters": False, "edit_metadata": False,
    "request": True,
    "kobo": True, "koreader": True, "opds": True, "api_keys": True,
    "tracking": True, "send_email": True,
}


def _perm_json(user: User) -> dict[str, Any]:
    try:
        data = json.loads(user.permissions or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def allowed_libraries(user: User) -> list[int] | None:
    """Library ids the user may see, or None for all of them. An API key limited
    to some libraries narrows this further."""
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
    return [int(i) for i in ids] if isinstance(ids, list) and ids else None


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
    """SQL condition limiting Items to what the user may see (None = no limit)."""
    conds = []
    ids = allowed_libraries(user)
    if ids is not None:
        conds.append(Item.library_id.in_(ids or [-1]))
    tags = blocked_tags(user)
    if tags:
        conds.append(_not_blocked(tags))
    if not conds:
        return None
    return conds[0] if len(conds) == 1 else and_(*conds)


def check_item(user: User, item: Item | None) -> Item:
    """Library check only (no database access). Prefer `check_item_async`."""
    if item is None:
        raise HTTPException(404, "Item not found")
    ids = allowed_libraries(user)
    if ids is not None and item.library_id not in ids:
        raise HTTPException(404, "Item not found")
    return item


async def check_item_async(session, user: User, item: Item | None) -> Item:
    """Library check plus blocked tags."""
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
    visible = allowed_libraries(user)
    if visible is not None and library_id not in visible:
        return False
    if permissions(user).get("upload_chapters"):
        only = chapter_upload_libraries(user)
        return only is None or library_id in only
    return everyone
