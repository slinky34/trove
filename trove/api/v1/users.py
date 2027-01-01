"""User management (admin), personal preferences, and the KOReader sync login."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove import homelibs
from trove.api.deps import current_admin, current_session_user, current_user
from trove.config import get_settings
from trove.db import get_session
from trove.models import Library, User
from trove.security import hash_password, verify_password

router = APIRouter(tags=["users"])

# Preference keys only the server writes.
SERVER_PREFS = ("feed_nonce", homelibs.KEY, homelibs.VIEWS)


class UserAdminOut(BaseModel):
    id: int
    username: str
    display_name: str | None
    is_admin: bool
    is_active: bool
    auto_approve_requests: bool
    kosync_username: str | None
    library_ids: list[int] | None = None
    permissions: dict[str, bool] = {}
    blocked_tags: list[str] = []
    # Libraries this user may upload chapters into; null = any they can see.
    chapter_libraries: list[int] | None = None
    # They still have to replace the password an admin gave them.
    must_change_password: bool = False
    # KOReader installs seen through the Trove plugin or progress sync.
    koreader_devices: list[dict[str, Any]] = []


USERNAME = r"^[A-Za-z0-9_.\-@]+$"


class UserCreate(BaseModel):
    username: str = Field(min_length=2, max_length=64, pattern=USERNAME)
    password: str = Field(min_length=8, max_length=256)
    display_name: str | None = None
    is_admin: bool = False
    auto_approve_requests: bool = False
    # Optional at creation (BookOrbit-style): libraries ([] or null = all) and permissions.
    library_ids: list[int] | None = None
    permissions: dict[str, bool] | None = None


class UserPatch(BaseModel):
    display_name: str | None = None
    password: str | None = Field(default=None, min_length=8, max_length=256)
    is_admin: bool | None = None
    is_active: bool | None = None
    auto_approve_requests: bool | None = None
    # [] or null = every library
    library_ids: list[int] | None = None
    permissions: dict[str, bool] | None = None
    # Items with any of these genres/tags are hidden from the user (case-insensitive).
    blocked_tags: list[str] | None = None
    chapter_libraries: list[int] | None = None


def _out(u: User) -> UserAdminOut:
    return UserAdminOut(
        id=u.id,
        username=u.username,
        display_name=u.display_name,
        is_admin=u.is_admin,
        is_active=u.is_active,
        auto_approve_requests=u.auto_approve_requests,
        kosync_username=u.kosync_username,
        library_ids=_libs(u),
        permissions=_perms(u),
        blocked_tags=_raw_perms(u).get("blocked_tags") or [],
        chapter_libraries=_raw_perms(u).get("chapter_libraries") or None,
        must_change_password=bool(u.must_change_password),
    )


def _libs(u: User) -> list[int] | None:
    try:
        ids = json.loads(u.library_ids) if u.library_ids else None
    except json.JSONDecodeError:
        return None
    return ids or None


def _raw_perms(u: User) -> dict[str, Any]:
    try:
        data = json.loads(u.permissions or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _perms(u: User) -> dict[str, bool]:
    from trove.api.access import DEFAULT_PERMS

    perms = dict(DEFAULT_PERMS)
    perms.update({k: bool(v) for k, v in _raw_perms(u).items() if k in DEFAULT_PERMS})
    return perms


@router.get("/users", response_model=list[UserAdminOut])
async def list_users(
    session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
):
    from trove.models import KoreaderDevice

    rows = await session.execute(select(User).order_by(User.username))
    devices: dict[int, list[dict[str, Any]]] = {}
    for d in (await session.scalars(select(KoreaderDevice).where(KoreaderDevice.retired.is_(False))
                                    .order_by(KoreaderDevice.last_seen_at.desc()))).all():
        devices.setdefault(d.user_id, []).append({
            "name": d.name or d.model or "KOReader", "plugin_version": d.plugin_version,
            "last_seen_at": d.last_seen_at.isoformat() if d.last_seen_at else None})
    out = []
    for u in rows.scalars():
        o = _out(u)
        o.koreader_devices = devices.get(u.id, [])
        out.append(o)
    return out


@router.post("/users", response_model=UserAdminOut, status_code=201)
async def create_user(
    payload: UserCreate,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
):
    clash = await session.scalar(
        select(User).where(func.lower(User.username) == payload.username.lower())
    )
    if clash:
        raise HTTPException(409, "That username is taken")
    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
        must_change_password=True,
        display_name=payload.display_name,
        is_admin=payload.is_admin,
        auto_approve_requests=payload.auto_approve_requests,
        library_ids=json.dumps(sorted(set(payload.library_ids))) if payload.library_ids else None,
    )
    if payload.permissions:
        from trove.api.access import DEFAULT_PERMS

        user.permissions = json.dumps({k: bool(v) for k, v in payload.permissions.items() if k in DEFAULT_PERMS})
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return _out(user)


@router.patch("/users/{user_id}", response_model=UserAdminOut)
async def update_user(
    user_id: int,
    payload: UserPatch,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(current_admin),
):
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(404, "No such user")
    if user.id == admin.id and (payload.is_admin is False or payload.is_active is False):
        raise HTTPException(400, "You can't remove your own admin access or disable yourself")
    for field in ("display_name", "is_admin", "is_active"):
        value = getattr(payload, field)
        if value is not None:
            setattr(user, field, value)
    if payload.password:
        user.password_hash = hash_password(payload.password)
        user.token_version = (user.token_version or 0) + 1  # sign out their sessions
        user.must_change_password = user.id != admin.id
    apply_access(user, payload)
    await session.commit()
    return _out(user)


def apply_access(user: User, payload: UserPatch) -> None:
    """What someone may see and do: the fields of `payload` that were given."""
    if payload.auto_approve_requests is not None:
        user.auto_approve_requests = payload.auto_approve_requests
    fields = payload.model_fields_set
    if "library_ids" in fields:
        user.library_ids = json.dumps(sorted(set(payload.library_ids))) if payload.library_ids else None
    if payload.permissions is not None or payload.blocked_tags is not None or "chapter_libraries" in fields:
        from trove.api.access import DEFAULT_PERMS

        data = _raw_perms(user)
        if payload.permissions is not None:
            data.update({k: bool(v) for k, v in payload.permissions.items() if k in DEFAULT_PERMS})
        if payload.blocked_tags is not None:
            data["blocked_tags"] = sorted({t.strip() for t in payload.blocked_tags if t.strip()})[:200]
        if "chapter_libraries" in fields:
            data["chapter_libraries"] = sorted(set(payload.chapter_libraries or []))
        user.permissions = json.dumps(data)


def passwords_off() -> bool:
    """Single sign-on only: a password works for admins alone."""
    from trove.api.v1.oidc import enabled

    return bool(get_settings().oidc_only and enabled())


def must_choose_password(user: User) -> bool:
    return bool(user.must_change_password) and (user.is_admin or not passwords_off())


@router.delete("/users/{user_id}", status_code=204)
async def delete_user(
    user_id: int, session: AsyncSession = Depends(get_session), admin: User = Depends(current_admin)
) -> None:
    if user_id == admin.id:
        raise HTTPException(400, "You can't delete your own account")
    user = await session.get(User, user_id)
    if user is not None:
        await session.delete(user)
        await session.commit()


# -- me -----------------------------------------------------------------------


@router.get("/me/permissions")
async def my_permissions(user: User = Depends(current_user)) -> dict[str, Any]:
    from trove.api.access import allowed_libraries, permissions

    return {"permissions": permissions(user), "library_ids": allowed_libraries(user)}


@router.get("/me/preferences")
async def get_preferences(user: User = Depends(current_user)) -> dict[str, Any]:
    try:
        return json.loads(user.preferences) if user.preferences else {}
    except json.JSONDecodeError:
        return {}


@router.put("/me/preferences")
async def put_preferences(
    body: dict[str, Any],
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    db_user = await session.get(User, user.id)
    # Server-managed keys survive a client saving an older copy of the blob
    # (the feed-link nonce: losing it would revive revoked feed links).
    try:
        old = json.loads(db_user.preferences or "{}")
    except json.JSONDecodeError:
        old = {}
    body = {k: v for k, v in body.items() if k not in SERVER_PREFS}
    body.update({k: old[k] for k in SERVER_PREFS if k in old})
    raw = json.dumps(body)
    if len(raw) > 64_000:
        raise HTTPException(413, "Preferences too large")
    db_user.preferences = raw
    await session.commit()
    return body


class HomeLibraries(BaseModel):
    # By library id: shown on Home or not. Null goes back to the server's setting.
    libraries: dict[int, bool | None] = Field(max_length=1000)


@router.patch("/me/home-libraries")
async def choose_home_libraries(
    payload: HomeLibraries,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict[str, dict[int, bool]]:
    """Choose which libraries your own home screen shows. Ones you don't name stay as they were."""
    from trove.api.access import allowed_libraries

    allowed = allowed_libraries(user)
    known = {i for i in (await session.execute(select(Library.id))).scalars() if allowed is None or i in allowed}
    if not payload.libraries.keys() <= known:
        raise HTTPException(404, "Library not found")
    db_user = await session.get(User, user.id)
    chosen = {**homelibs.choices(db_user), **payload.libraries}
    chosen = {k: v for k, v in chosen.items() if v is not None}
    try:
        prefs = json.loads(db_user.preferences or "{}")
    except json.JSONDecodeError:
        prefs = {}
    prefs[homelibs.KEY] = chosen
    db_user.preferences = json.dumps(prefs)
    await session.commit()
    return {"libraries": chosen}


class LibraryView(BaseModel):
    view: str | None = Field(default=None, pattern="^(items|series)$")
    sort: str | None = Field(default=None, pattern="^(title|updated|added|published|series)$")
    series_sort: str | None = Field(default=None, pattern="^(name|added|updated)$")
    layout: str | None = Field(default=None, pattern="^(grid|table)$")


@router.patch("/me/library-views/{library_id}")
async def keep_library_view(
    library_id: int,
    payload: LibraryView,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict[str, str]:
    """Remember how you have a library's page, so it opens that way next time. What you don't send stays."""
    from trove.api.access import allowed_libraries

    allowed = allowed_libraries(user)
    known = await session.scalar(select(Library.id).where(Library.id == library_id))
    if known is None or (allowed is not None and library_id not in allowed):
        raise HTTPException(404, "Library not found")
    db_user = await session.get(User, user.id)
    views = homelibs.views(db_user)
    views[str(library_id)] = {**views.get(str(library_id), {}), **payload.model_dump(exclude_none=True)}
    try:
        prefs = json.loads(db_user.preferences or "{}")
    except json.JSONDecodeError:
        prefs = {}
    prefs[homelibs.VIEWS] = views
    db_user.preferences = json.dumps(prefs)
    await session.commit()
    return views[str(library_id)]


class PasswordChange(BaseModel):
    # Not needed by someone who has to replace a password they were given: they just signed in with it.
    current_password: str | None = None
    new_password: str = Field(min_length=8, max_length=256)


@router.put("/me/password")
async def change_password(
    payload: PasswordChange,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_session_user),
) -> dict[str, Any]:
    """Change your password. Every other session is signed out; this one gets
    fresh tokens in the response."""
    from trove.api.v1.auth import _issue

    db_user = await session.get(User, user.id)
    from trove import ratelimit

    key = f"password:{user.id}"
    ratelimit.check(key)
    if not db_user.must_change_password and not verify_password(payload.current_password or "", db_user.password_hash):
        ratelimit.failed(key)
        raise HTTPException(400, "Current password is wrong")
    if db_user.must_change_password and verify_password(payload.new_password, db_user.password_hash):
        raise HTTPException(400, "Choose a different password from the one you were given")
    db_user.password_hash = hash_password(payload.new_password)
    db_user.must_change_password = False
    db_user.token_version = (db_user.token_version or 0) + 1
    await session.commit()
    return _issue(db_user).model_dump()


class KosyncLogin(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=4, max_length=256)


@router.get("/me/koreader")
async def koreader_info(user: User = Depends(current_user)) -> dict[str, Any]:
    base = get_settings().external_url.rstrip("/")
    return {
        "kosync_url": f"{base}/kosync",
        "opds_url": f"{base}/opds",
        "kosync_username": user.kosync_username,
        "configured": bool(user.kosync_key_hash),
        "plugin_url": "/api/v1/koreader/plugin.zip",
    }


@router.put("/me/koreader")
async def set_koreader_login(
    payload: KosyncLogin,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    clash = await session.scalar(
        select(User).where(User.kosync_username == payload.username, User.id != user.id)
    )
    if clash:
        raise HTTPException(409, "Another user already has that sync username")
    db_user = await session.get(User, user.id)
    db_user.kosync_username = payload.username
    # KOReader hashes the password with md5 before sending; store a hash of that.
    key = hashlib.md5(payload.password.encode()).hexdigest()  # noqa: S324 - protocol-defined
    db_user.kosync_key_hash = hash_password(key)
    await session.commit()
    return await koreader_info(db_user)


@router.delete("/me/koreader", status_code=204)
async def clear_koreader_login(
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> None:
    db_user = await session.get(User, user.id)
    db_user.kosync_username = None
    db_user.kosync_key_hash = None
    await session.commit()


# -- AniList (manga progress sync) ---------------------------------------------------


class AniListLogin(BaseModel):
    token: str = Field(min_length=20, max_length=4000)


async def _anilist_row(session: AsyncSession, user_id: int):
    from trove.models import UserIntegration

    return await session.scalar(
        select(UserIntegration).where(UserIntegration.user_id == user_id, UserIntegration.provider == "anilist")
    )


@router.get("/me/anilist")
async def get_anilist(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    row = await _anilist_row(session, user.id)
    if row is None:
        return {"connected": False}
    return {
        "connected": True,
        "username": row.remote_username,
        "enabled": row.enabled,
        "last_sync_at": row.last_sync_at,
        "last_error": row.last_error,
    }


@router.put("/me/anilist")
async def set_anilist(payload: AniListLogin, session: AsyncSession = Depends(get_session),
                      user: User = Depends(current_user)) -> dict[str, Any]:
    from trove import anilist
    from trove.models import UserIntegration

    token = payload.token.strip()
    try:
        who = await anilist.viewer(token)
    except anilist.AniListError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - network
        raise HTTPException(502, f"Couldn't reach AniList: {exc}") from exc
    row = await _anilist_row(session, user.id)
    if row is None:
        row = UserIntegration(user_id=user.id, provider="anilist", access_token=token)
        session.add(row)
    row.access_token = token
    row.remote_user_id = str(who["id"])
    row.remote_username = str(who.get("name") or "")[:128]
    row.enabled = True
    row.sync_progress = True
    row.last_error = None
    await session.commit()
    return await get_anilist(session, user)


@router.delete("/me/anilist", status_code=204)
async def delete_anilist(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> None:
    row = await _anilist_row(session, user.id)
    if row is not None:
        await session.delete(row)
        await session.commit()


# -- personal API keys -------------------------------------------------------------------


class ApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    expires_days: int | None = Field(default=None, ge=1, le=3650)
    read_only: bool = False
    library_ids: list[int] | None = None


def _key_out(k) -> dict[str, Any]:
    return {
        "id": k.id,
        "name": k.name,
        "prefix": k.prefix,
        "created_at": k.created_at,
        "last_used_at": k.last_used_at,
        "expires_at": k.expires_at,
        "read_only": bool(k.read_only),
        "library_ids": apikeys_scope(k),
    }


def apikeys_scope(k) -> list[int] | None:
    from trove.apikeys import scope_libraries

    return scope_libraries(k)


@router.get("/me/api-keys")
async def list_api_keys(
    session: AsyncSession = Depends(get_session), user: User = Depends(current_session_user)
) -> list[dict[str, Any]]:
    from trove.models import ApiKey

    rows = await session.execute(
        select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.created_at.desc())
    )
    return [_key_out(k) for k in rows.scalars()]


@router.post("/me/api-keys", status_code=201)
async def create_api_key(
    body: ApiKeyIn, session: AsyncSession = Depends(get_session), user: User = Depends(current_session_user)
) -> dict[str, Any]:
    """Make a key. The key itself is in this response only; Trove keeps a hash."""
    from trove.api.access import require

    require(user, "api_keys")
    from trove import apikeys
    from trove.models import ApiKey

    count = await session.scalar(select(func.count()).select_from(ApiKey).where(ApiKey.user_id == user.id))
    if (count or 0) >= 50:
        raise HTTPException(400, "That's 50 keys already. Revoke some you no longer use.")
    libs = body.library_ids or None
    if libs:
        from trove.api.access import allowed_libraries

        mine = allowed_libraries(user)
        if mine is not None and any(i not in mine for i in libs):
            raise HTTPException(400, "You can only limit a key to libraries you can see")
    row, key = await apikeys.create(session, user, body.name, body.expires_days, body.read_only, libs)
    await session.commit()
    await session.refresh(row)
    return {**_key_out(row), "key": key}


@router.delete("/me/api-keys/{key_id}", status_code=204)
async def revoke_api_key(
    key_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_session_user)
) -> None:
    from trove.models import ApiKey

    row = await session.get(ApiKey, key_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(404, "No such key")
    await session.delete(row)
    await session.commit()
