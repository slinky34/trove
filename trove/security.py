"""Password hashing and JWT issuing/verification."""

from __future__ import annotations

import datetime as dt
import secrets
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from trove.config import get_settings

_hasher = PasswordHasher()
ALGORITHM = "HS256"
TokenType = Literal["access", "refresh"]


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        _hasher.verify(hashed, password)
    except (VerifyMismatchError, InvalidHashError):
        return False
    return True


def needs_rehash(hashed: str) -> bool:
    try:
        return _hasher.check_needs_rehash(hashed)
    except InvalidHashError:
        return True


def create_token(subject: str | int, token_type: TokenType = "access") -> str:
    settings = get_settings()
    now = dt.datetime.now(dt.UTC)
    if token_type == "access":
        expires = now + dt.timedelta(minutes=settings.access_token_ttl_minutes)
    else:
        expires = now + dt.timedelta(days=settings.refresh_token_ttl_days)
    payload = {
        "sub": str(subject),
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": secrets.token_urlsafe(12),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def decode_token(token: str, expect: TokenType = "access") -> dict[str, Any]:
    """Raises jwt.PyJWTError (incl. ExpiredSignatureError) on anything invalid."""
    payload = jwt.decode(token, get_settings().secret_key, algorithms=[ALGORITHM])
    if payload.get("type") != expect:
        raise jwt.InvalidTokenError(f"expected {expect} token, got {payload.get('type')!r}")
    return payload


def generate_sync_token() -> str:
    """Opaque token embedded in the Kobo sync URL; it is the device's only credential."""
    return secrets.token_hex(16)
