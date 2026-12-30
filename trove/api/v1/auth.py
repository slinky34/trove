"""Registration, login, refresh, and the current-user endpoint."""

from __future__ import annotations

import asyncio
import datetime as dt

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_user
from trove.config import get_settings
from trove.db import get_session
from trove.models import User
from trove.schemas import LoginRequest, RefreshRequest, RegisterRequest, TokenPair, UserOut
from trove.security import (
    create_token,
    decode_token,
    hash_password,
    needs_rehash,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _issue(user: User) -> TokenPair:
    from trove.api.v1.users import must_choose_password

    settings = get_settings()
    return TokenPair(
        access_token=create_token(user.id, "access", user.token_version or 0),
        refresh_token=create_token(user.id, "refresh", user.token_version or 0),
        expires_in=settings.access_token_ttl_minutes * 60,
        must_change_password=must_choose_password(user),
    )


@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest, session: AsyncSession = Depends(get_session)
) -> TokenPair:
    # One at a time: two simultaneous sign-ups on a fresh install must not both
    # see "no users yet" and both become admin.
    async with _register_lock:
        return await _register(payload, session)


_register_lock = asyncio.Lock()


async def _register(payload: RegisterRequest, session: AsyncSession) -> TokenPair:
    settings = get_settings()
    user_count = await session.scalar(select(func.count()).select_from(User))

    # The first account always succeeds and becomes admin — that is how a fresh
    # install is bootstrapped. After that, registration obeys the setting.
    is_first = user_count == 0
    if not is_first and not settings.open_registration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is closed. Ask an administrator to create your account.",
        )

    existing = await session.scalar(
        select(User).where(func.lower(User.username) == payload.username.lower())
    )
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That username is taken")

    user = User(
        username=payload.username,
        email=payload.email,
        display_name=payload.display_name or payload.username,
        password_hash=hash_password(payload.password),
        is_admin=is_first,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return _issue(user)


@router.post("/login", response_model=TokenPair)
async def login(payload: LoginRequest, request: Request,
                session: AsyncSession = Depends(get_session)) -> TokenPair:
    from trove import ratelimit

    keys = ratelimit.account_keys("user", payload.username, request)
    ratelimit.check(*keys)
    user = await session.scalar(
        select(User).where(func.lower(User.username) == payload.username.lower())
    )
    # Same error for "no such user" and "wrong password" so the endpoint cannot be
    # used to enumerate accounts.
    if user is None or not verify_password(payload.password, user.password_hash):
        ratelimit.failed(*keys)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password"
        )
    ratelimit.succeeded(keys[1])  # only this pair: one good sign-in never clears a guesser's count
    from trove.api.v1.oidc import enabled as oidc_enabled

    if get_settings().oidc_only and oidc_enabled() and not user.is_admin:
        # SSO-only: passwords stay usable by admins as a break-glass way in.
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Sign in with single sign-on")
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="This account is disabled"
        )

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)
    user.last_login_at = dt.datetime.now(dt.UTC)
    session.add(user)
    await session.commit()
    return _issue(user)


@router.post("/proxy", response_model=TokenPair)
async def proxy_login(request: Request, session: AsyncSession = Depends(get_session)) -> TokenPair:
    """Sign in as whoever the trusted reverse proxy says (Remote-User)."""
    from trove import proxyauth

    try:
        user = await proxyauth.user_from_headers(session, request.client.host if request.client else None,
                                                 request.headers)
    except proxyauth.ProxyAuthError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
    return _issue(user)


@router.post("/refresh", response_model=TokenPair)
async def refresh(
    payload: RefreshRequest, session: AsyncSession = Depends(get_session)
) -> TokenPair:
    try:
        claims = decode_token(payload.refresh_token, expect="refresh")
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        ) from exc
    user = await session.get(User, int(claims["sub"]))
    if user is None or not user.is_active or int(claims.get("ver", 0)) != (user.token_version or 0):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )
    return _issue(user)


@router.get("/status")
async def status_(session: AsyncSession = Depends(get_session)) -> dict:
    """Public: lets the sign-in page offer "create account" only when it can work."""
    users = await session.scalar(select(func.count()).select_from(User)) or 0
    from trove import proxyauth

    return {"setup_required": users == 0, "open_registration": get_settings().open_registration,
            "proxy_auth": proxyauth.enabled()}


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(current_user)) -> UserOut:
    from trove.api.access import permissions
    from trove.api.v1.users import must_choose_password

    out = UserOut.model_validate(user)
    out.must_change_password = must_choose_password(user)
    out.own_libraries = permissions(user)["own_libraries"]
    return out
