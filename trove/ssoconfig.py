"""Single sign-on settings saved from the web (Settings → Users → Single sign-on).

The same settings can come from environment variables (TROVE_OIDC_*,
TROVE_AUTH_PROXY_*). A value saved here wins over the environment; a value
never saved here keeps the environment's. Saved values are laid over the
process-wide Settings object, so the OIDC and proxy code read one place.

Stored in provider_connections (encrypted column) under one reserved name.
"""

from __future__ import annotations

import ipaddress
import json
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.config import get_settings
from trove.models import ProviderConnection

ROW = "cfg_sso"

# key -> type
KEYS: dict[str, type] = {
    "oidc_provider": str,  # preset label only (authentik/authelia/pocketid/latchkey/other)
    "oidc_issuer": str,
    "oidc_client_id": str,
    "oidc_client_secret": str,
    "oidc_name": str,
    "oidc_scopes": str,
    "oidc_auto_register": bool,
    "oidc_admin_group": str,
    "oidc_only": bool,
    "auth_proxy_header": str,
    "auth_proxy_trusted": str,
    "auth_proxy_name_header": str,
    "auth_proxy_groups_header": str,
    "auth_proxy_admin_group": str,
    "auth_proxy_auto_register": bool,
}
SECRETS = {"oidc_client_secret"}
# Settings fields that may be None when blank (the rest become "").
_NULLABLE = {"oidc_issuer", "oidc_client_id", "oidc_client_secret", "oidc_admin_group", "auth_proxy_header",
             "auth_proxy_name_header", "auth_proxy_groups_header", "auth_proxy_admin_group"}

_env: dict[str, Any] | None = None
_env_owner: int | None = None  # id() of the Settings object _env was read from
_saved: dict[str, Any] = {}


class SsoConfigError(ValueError):
    pass


def _env_values() -> dict[str, Any]:
    """What the environment said, captured before anything saved is laid over it."""
    global _env, _env_owner, _saved
    s = get_settings()
    if _env is None or _env_owner != id(s):
        _env_owner, _saved = id(s), {}
        _env = {k: getattr(s, k, "" if k == "oidc_provider" else None) for k in KEYS}
    return _env


async def _row(session: AsyncSession) -> ProviderConnection | None:
    return await session.scalar(select(ProviderConnection).where(ProviderConnection.provider == ROW))


async def load_saved(session: AsyncSession) -> dict[str, Any]:
    row = await _row(session)
    if not row or not row.credentials:
        return {}
    try:
        data = json.loads(row.credentials) or {}
    except json.JSONDecodeError:
        return {}
    return {k: v for k, v in data.items() if k in KEYS}


def apply(saved: dict[str, Any]) -> None:
    """Lay saved values over the environment's on the live Settings object."""
    global _saved
    env = _env_values()
    s = get_settings()
    _saved = dict(saved)
    for key in KEYS:
        if key == "oidc_provider":
            continue
        value = saved[key] if key in saved else env.get(key)
        if KEYS[key] is str and key in _NULLABLE and value == "":
            value = None
        if key == "oidc_name" and not value:
            value = "SSO"
        if key == "oidc_scopes" and not value:
            value = "openid profile email"
        setattr(s, key, value)
    # A new issuer needs a fresh discovery document.
    from trove.api.v1 import oidc

    oidc._discovery.clear()
    oidc._discovery_at = 0.0


async def refresh(session: AsyncSession) -> None:
    apply(await load_saved(session))


def _clean(key: str, value: Any) -> Any:
    kind = KEYS[key]
    if kind is bool:
        return bool(value)
    value = "" if value is None else str(value).strip()
    if len(value) > 2000:
        raise SsoConfigError(f"{key} is too long")
    if key == "oidc_issuer" and value:
        u = urlparse(value)
        if u.scheme not in ("http", "https") or not u.netloc:
            raise SsoConfigError("The issuer must be a full address starting with https:// (or http:// on your network)")
        value = value.rstrip("/")
    if key == "auth_proxy_trusted" and value:
        parts = [p.strip() for p in value.split(",") if p.strip()]
        for part in parts:
            try:
                net = ipaddress.ip_network(part, strict=False)
            except ValueError as exc:
                raise SsoConfigError(f"“{part}” isn't an IP address or range like 172.18.0.0/16") from exc
            if net.prefixlen == 0:
                raise SsoConfigError("Trusting every address would let anyone sign in as anyone. List your proxy's address.")
        value = ", ".join(parts)
    if key in ("auth_proxy_header", "auth_proxy_name_header", "auth_proxy_groups_header") and value:
        if not all(c.isalnum() or c == "-" for c in value):
            raise SsoConfigError(f"“{value}” isn't a header name (letters, digits and dashes)")
    if key == "oidc_scopes" and value and "openid" not in value.split():
        value = "openid " + value
    return value


async def save(session: AsyncSession, patch: dict[str, Any]) -> None:
    """Save the keys in patch. A key set to None goes back to the environment's value.
    A blank or True client secret keeps the stored one; False clears it."""
    saved = await load_saved(session)
    for key, value in patch.items():
        if key not in KEYS:
            continue
        if key in SECRETS:
            if value is None or value == "" or value is True:
                continue
            if value is False:
                saved[key] = ""
                continue
        if value is None:
            saved.pop(key, None)
            continue
        saved[key] = _clean(key, value)
    row = await _row(session) or ProviderConnection(provider=ROW)
    row.credentials = json.dumps(saved)
    row.enabled = True
    session.add(row)
    await session.commit()
    apply(saved)


def view() -> dict[str, Any]:
    """Effective values for the settings page; the secret only as stored-or-not."""
    s = get_settings()
    env = _env_values()
    values: dict[str, Any] = {}
    source: dict[str, str] = {}
    for key in KEYS:
        if key == "oidc_provider":
            values[key] = _saved.get(key, "")
        else:
            v = getattr(s, key)
            values[key] = bool(v) if key in SECRETS else ("" if v is None else v)
        source[key] = "saved" if key in _saved else ("env" if env.get(key) not in (None, "") else "default")
    base = s.external_url.rstrip("/")
    return {
        "values": values,
        "source": source,
        "redirect_uri": base + "/api/v1/auth/oidc/callback",
        "external_url": base,
        "external_url_is_default": base in ("", "http://localhost:11881"),
    }
