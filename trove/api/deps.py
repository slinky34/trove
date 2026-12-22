"""Shared FastAPI dependencies: authentication and common query params."""

from __future__ import annotations

import jwt
from fastapi import Depends, Header, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.db import get_session
from trove.models import User
from trove.security import decode_token

# auto_error=False so we can return a consistent 401 body instead of FastAPI's.
bearer_scheme = HTTPBearer(auto_error=False)

CREDENTIALS_ERROR = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


READ_ONLY_ERROR = HTTPException(status.HTTP_403_FORBIDDEN, "This API key is read-only")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


# What still works for someone who has to choose their own password first.
BEFORE_PASSWORD_CHANGE = ("/auth/me", "/me/password")


def own_password_first(request: Request, user: User) -> None:
    """Stop someone still on the password an admin gave them. API keys aren't affected."""
    if not user.must_change_password or request.url.path.endswith(BEFORE_PASSWORD_CHANGE):
        return
    from trove.api.v1.users import must_choose_password

    if must_choose_password(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Choose your own password first: open Trove in a browser and sign in.")


async def current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
    x_api_key: str | None = Header(default=None),
) -> User:
    from trove import apikeys
    from trove.api.access import bind_viewer

    # Personal API keys (Settings → Account), as "Bearer trove_…" or X-Api-Key.
    key = x_api_key or (credentials.credentials if credentials else None)
    if apikeys.is_key(key):
        user = await apikeys.user_for(session, key)
        if user is None:
            raise CREDENTIALS_ERROR
        if getattr(user, "_key_read_only", False) and request.method not in SAFE_METHODS:
            raise READ_ONLY_ERROR
        return await bind_viewer(session, user)
    if credentials is None or not credentials.credentials:
        raise CREDENTIALS_ERROR
    try:
        payload = decode_token(credentials.credentials, expect="access")
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        ) from exc
    except jwt.PyJWTError as exc:
        raise CREDENTIALS_ERROR from exc

    user = await session.get(User, int(payload["sub"]))
    if user is None or not user.is_active or int(payload.get("ver", 0)) != (user.token_version or 0):
        raise CREDENTIALS_ERROR
    own_password_first(request, user)
    return await bind_viewer(session, user)


async def current_user_or_query_token(
    request: Request,
    access_token: str | None = Query(default=None),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
    x_api_key: str | None = Header(default=None),
) -> User:
    """Auth for endpoints the browser cannot send a header to.

    `<img src>`, `<a download>` and the audio player all issue plain GETs, so
    covers and file downloads accept the access token as a query parameter.

    The tradeoff is deliberate and bounded: the token appears in access logs and
    Referer headers, so it is accepted *only* on these read-only media endpoints,
    it is the short-lived access token (never the refresh token), and the header
    is still preferred when present. Anything that mutates state requires the
    header.
    """
    if x_api_key or (credentials is not None and credentials.credentials):
        return await current_user(request, credentials, session, x_api_key)
    if not access_token:
        raise CREDENTIALS_ERROR
    from trove import apikeys
    from trove.api.access import bind_viewer

    if apikeys.is_key(access_token):
        user = await apikeys.user_for(session, access_token)
        if user is None:
            raise CREDENTIALS_ERROR
        if getattr(user, "_key_read_only", False) and request.method not in SAFE_METHODS:
            raise READ_ONLY_ERROR
        return await bind_viewer(session, user)
    try:
        payload = decode_token(access_token, expect="access")
    except jwt.PyJWTError as exc:
        raise CREDENTIALS_ERROR from exc
    user = await session.get(User, int(payload["sub"]))
    if user is None or not user.is_active or int(payload.get("ver", 0)) != (user.token_version or 0):
        raise CREDENTIALS_ERROR
    own_password_first(request, user)
    return await bind_viewer(session, user)


async def current_session_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
    x_api_key: str | None = Header(default=None),
) -> User:
    """A signed-in person, not an API key: for managing the keys themselves,
    so a leaked key can't mint more keys."""
    from trove import apikeys

    if x_api_key or (credentials is not None and apikeys.is_key(credentials.credentials)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Sign in to Trove to manage API keys")
    return await current_user(request, credentials, session, None)


async def current_admin(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required"
        )
    return user


class Pagination:
    def __init__(
        self,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> None:
        self.limit = limit
        self.offset = offset


async def metadata_editor(user: User = Depends(current_user)) -> User:
    """Admins, or people given "Edit metadata" in Users → Access."""
    from trove.api.access import require

    require(user, "edit_metadata")
    return user


async def item_editor(item_id: int, session: AsyncSession = Depends(get_session),
                      user: User = Depends(current_user)) -> User:
    """Like `metadata_editor`, plus anyone for the items in their own library."""
    from trove.api.access import owns_library, require
    from trove.models import Item

    # The id only: a loaded Item would sit in the session without what the endpoint loads with it.
    library_id = await session.scalar(select(Item.library_id).where(Item.id == item_id))
    if library_id is None:
        raise HTTPException(404, "Item not found")
    if not owns_library(user, library_id):
        require(user, "edit_metadata")
    return user


async def series_editor(series_id: int, session: AsyncSession = Depends(get_session),
                        user: User = Depends(current_user)) -> User:
    """Admins, and anyone for the series in their own library."""
    from trove.api.access import owns_library
    from trove.models import Series

    library_id = await session.scalar(select(Series.library_id).where(Series.id == series_id))
    if library_id is None:
        raise HTTPException(404, "Series not found")
    if not owns_library(user, library_id):
        return await current_admin(user)
    return user
