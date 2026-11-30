"""Per-user library access and permissions (Kavita / Audiobookshelf style).

Admins see everything. Other users see the libraries listed on their account
(or all, when none are listed), and can be denied downloading, uploading or
requesting.
"""

from __future__ import annotations

import json

from fastapi import HTTPException

from trove.models import Item, User

DEFAULT_PERMS = {"download": True, "upload": False, "request": True}


def allowed_libraries(user: User) -> list[int] | None:
    """Library ids the user may see, or None for all of them."""
    if user.is_admin or not user.library_ids:
        return None
    try:
        ids = json.loads(user.library_ids)
    except (TypeError, json.JSONDecodeError):
        return None
    return [int(i) for i in ids] if isinstance(ids, list) else None


def permissions(user: User) -> dict[str, bool]:
    if user.is_admin:
        return {k: True for k in DEFAULT_PERMS}
    perms = dict(DEFAULT_PERMS)
    try:
        perms.update({k: bool(v) for k, v in json.loads(user.permissions or "{}").items() if k in perms})
    except (TypeError, json.JSONDecodeError, AttributeError):
        pass
    return perms


def library_condition(user: User):
    """SQL condition limiting Items to the user's libraries (None = no limit)."""
    ids = allowed_libraries(user)
    return None if ids is None else Item.library_id.in_(ids or [-1])


def check_item(user: User, item: Item | None) -> Item:
    if item is None:
        raise HTTPException(404, "Item not found")
    ids = allowed_libraries(user)
    if ids is not None and item.library_id not in ids:
        raise HTTPException(404, "Item not found")
    return item


def require(user: User, perm: str) -> None:
    if not permissions(user).get(perm):
        raise HTTPException(403, f"Your account isn't allowed to {perm}")
