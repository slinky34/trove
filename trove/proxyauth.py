"""Sign-in by a trusted reverse proxy (forward auth).

Authelia, Authentik, oauth2-proxy and friends check the user themselves and
pass the username to the app in a header (Remote-User). Anyone could send that
header, so Trove only believes it when the request comes straight from one of
the proxy addresses listed in TROVE_AUTH_PROXY_TRUSTED. With no list, or no
header name, it's off.
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import re
import secrets

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.config import get_settings
from trove.models import User
from trove.security import hash_password


class ProxyAuthError(Exception):
    pass


def enabled() -> bool:
    s = get_settings()
    return bool(s.auth_proxy_header and s.auth_proxy_trusted.strip())


def trusted(host: str | None) -> bool:
    if not host:
        return False
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    for part in get_settings().auth_proxy_trusted.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if addr in ipaddress.ip_network(part, strict=False):
                return True
        except ValueError:
            continue
    return False


def _groups(raw: str | None) -> list[str]:
    return [g.strip() for g in re.split(r"[,;|]", raw or "") if g.strip()]


async def user_from_headers(session: AsyncSession, host: str | None, headers) -> User:
    s = get_settings()
    if not enabled():
        raise ProxyAuthError("Proxy sign-in isn't set up")
    if not trusted(host):
        raise ProxyAuthError("This request didn't come from a trusted proxy")
    username = (headers.get(s.auth_proxy_header) or "").strip()[:64]
    if not username:
        raise ProxyAuthError("The proxy didn't say who you are")
    user = await session.scalar(select(User).where(func.lower(User.username) == username.lower()))
    groups = _groups(headers.get(s.auth_proxy_groups_header)) if s.auth_proxy_groups_header else []
    is_admin = bool(s.auth_proxy_admin_group and s.auth_proxy_admin_group in groups)
    if user is None:
        if not s.auth_proxy_auto_register:
            raise ProxyAuthError(f"There's no Trove account called {username}. Ask an admin to create one.")
        first = (await session.scalar(select(func.count()).select_from(User))) == 0
        name = (headers.get(s.auth_proxy_name_header) or "").strip()[:255] if s.auth_proxy_name_header else ""
        user = User(username=username, display_name=name or None,
                    password_hash=hash_password(secrets.token_urlsafe(32)),  # no password login
                    is_admin=first or is_admin, is_active=True)
        session.add(user)
    elif s.auth_proxy_admin_group:
        user.is_admin = is_admin
    if not user.is_active:
        raise ProxyAuthError("This account is disabled")
    user.last_login_at = dt.datetime.now(dt.UTC)
    await session.commit()
    await session.refresh(user)
    return user
