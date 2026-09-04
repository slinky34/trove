"""Encryption at rest for stored credentials.

What is protected and what is not
---------------------------------
This protects the *database*. A leaked `trove.db` — a support bundle, a backup
of just the database, a snapshot pasted into an issue — yields no usable
provider tokens without the key. It does not protect a fully compromised host:
if an attacker has both the database and the key, they have the credentials.
That is the realistic threat model for self-hosted software, and it is worth
being explicit rather than implying more.

Where the key lives
-------------------
`TROVE_ENCRYPTION_KEYS` (preferred) keeps the key out of the data volume
entirely, so database and key are separated. If it is unset, Trove generates one
on first boot and stores it at `<data_dir>/credentials.key` with mode 0600 —
convenient, and still protects the database on its own, but note that a backup of
the whole data directory then contains both halves.

Rotation
--------
`TROVE_ENCRYPTION_KEYS` is an ordered list. The first key encrypts; every key can
decrypt. So rotating is:

    1. TROVE_ENCRYPTION_KEYS="<new>,<old>"   -> restart; new writes use <new>
    2. trove rotate-credentials              -> re-encrypts everything with <new>
    3. TROVE_ENCRYPTION_KEYS="<new>"         -> restart; retire <old>

Nothing breaks in between, which is the whole point of supporting a list.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import secrets
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import Text, TypeDecorator

from trove.config import get_settings

log = logging.getLogger(__name__)

# Marks a value as ciphertext. Without it we could not tell an encrypted value
# from a legacy plaintext one, and an upgrade would have to be all-or-nothing.
PREFIX = "enc:v1:"
KEYFILE_NAME = "credentials.key"
_HKDF_INFO = b"trove-credential-encryption-v1"
# Below this, key material is too weak to be worth pretending about; we warn
# rather than refuse, so an existing install still boots.
MIN_KEY_BYTES = 16


class CredentialDecryptionError(RuntimeError):
    """Ciphertext could not be decrypted by any configured key.

    Almost always means the key changed or was lost. Raised loudly instead of
    returning None, because silently treating a credential as absent would look
    like "the provider disconnected itself".
    """


def generate_key() -> str:
    """A fresh key, safe to paste into TROVE_ENCRYPTION_KEYS."""
    return Fernet.generate_key().decode()


def _coerce(material: str) -> bytes:
    """Turn arbitrary key material into a 32-byte Fernet key.

    A real Fernet key is used as-is so keys survive a round trip through the
    config. Anything else is stretched with HKDF, so an operator can paste
    `openssl rand -base64 32` and have it work.
    """
    material = material.strip()
    if not material:
        raise ValueError("empty encryption key")
    try:
        raw = base64.urlsafe_b64decode(material)
        if len(raw) == 32:
            return material.encode()
    except (ValueError, TypeError):
        pass

    if len(material.encode()) < MIN_KEY_BYTES:
        log.warning(
            "encryption key material is only %d bytes; use at least %d "
            "(generate one with: trove keygen)",
            len(material.encode()),
            MIN_KEY_BYTES,
        )
    derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_HKDF_INFO).derive(
        material.encode()
    )
    return base64.urlsafe_b64encode(derived)


def _keyfile_path() -> Path:
    return get_settings().data_dir / KEYFILE_NAME


def _load_or_create_keyfile() -> str:
    path = _keyfile_path()
    if path.is_file():
        try:
            return path.read_text().strip()
        except PermissionError as exc:
            # Usually means the file was created by root (a `docker exec`, say)
            # while the server runs as PUID. Say so, rather than surfacing a bare
            # EACCES from deep inside a request.
            raise RuntimeError(
                f"{path} exists but is not readable by this process. Fix its "
                f"ownership (chown to the PUID/PGID Trove runs as) or set "
                f"TROVE_ENCRYPTION_KEYS to its contents."
            ) from exc

    path.parent.mkdir(parents=True, exist_ok=True)
    key = generate_key()
    # Create with 0600 from the start rather than writing then chmod-ing, so the
    # key is never briefly world-readable.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, key.encode())
    finally:
        os.close(fd)
    log.warning(
        "generated a credential encryption key at %s. It sits beside the "
        "database, so a backup of the data directory contains both. To separate "
        "them, set TROVE_ENCRYPTION_KEYS to this value and delete the file.",
        path,
    )
    return key


@lru_cache
def _cipher() -> MultiFernet:
    """MultiFernet decrypts with any configured key and encrypts with the first."""
    settings = get_settings()
    configured = [k for k in settings.encryption_key_list if k.strip()]
    if not configured:
        configured = [_load_or_create_keyfile()]
    return MultiFernet([Fernet(_coerce(k)) for k in configured])


def reset_cipher_cache() -> None:
    """Drop the cached cipher. Used by tests and after key changes."""
    _cipher.cache_clear()


def encrypt(value: str | None) -> str | None:
    if value is None:
        return None
    if not value:
        return value
    return PREFIX + _cipher().encrypt(value.encode()).decode()


def is_encrypted(value: str | None) -> bool:
    return bool(value) and value.startswith(PREFIX)


def decrypt(value: str | None) -> str | None:
    """Decrypt, tolerating values written before encryption was enabled.

    Legacy plaintext is returned as-is and logged once per process. Upgrading
    should not lock anyone out of their own integrations; the migration
    re-encrypts everything, and this is the safety net if it did not run.
    """
    if value is None or value == "":
        return value
    if not is_encrypted(value):
        _warn_plaintext_once()
        return value
    try:
        return _cipher().decrypt(value[len(PREFIX) :].encode()).decode()
    except InvalidToken as exc:
        raise CredentialDecryptionError(
            "Stored credential could not be decrypted. TROVE_ENCRYPTION_KEYS has "
            "probably changed — add the previous key to the list, or disconnect "
            "and reconnect the integration."
        ) from exc


_warned_plaintext = False


def _warn_plaintext_once() -> None:
    global _warned_plaintext
    if not _warned_plaintext:
        _warned_plaintext = True
        log.warning(
            "found an unencrypted credential in the database; it will be "
            "encrypted next time it is written. Run `trove rotate-credentials` "
            "to re-encrypt everything now."
        )


def decrypt_or_none(value: str | None) -> str | None:
    """Decrypt, yielding None instead of raising when the key does not match.

    Used when loading rows. Raising here would make *any* query touching the
    table fail — including the settings page an operator needs in order to fix
    the problem — so a lost key degrades to "this credential is unreadable"
    rather than taking the instance down. The failure is logged at ERROR, and
    `decrypt()` remains strict for callers that want to handle it explicitly.
    """
    try:
        return decrypt(value)
    except CredentialDecryptionError as exc:
        log.error("%s", exc)
        return None


class EncryptedText(TypeDecorator):
    """A Text column that is encrypted in the database and plain in Python.

    Done at the column level so no call site has to remember; a new secret is
    protected by declaring its column with this type.
    """

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect) -> str | None:  # noqa: ANN001
        return encrypt(value)

    def process_result_value(self, value: str | None, dialect) -> str | None:  # noqa: ANN001
        return decrypt_or_none(value)


# -- verify-only secrets ----------------------------------------------------


def hash_token(token: str) -> str:
    """Hash a bearer token that only ever needs to be *checked*, never read back.

    Used for Kobo sync tokens. They are 128-bit random values, so a single
    SHA-256 is sufficient — there is nothing to brute-force — and unlike
    encryption it stays indexable while making the stored form useless to an
    attacker even if they also hold the encryption key.
    """
    return hashlib.sha256(token.encode()).hexdigest()


def token_matches(token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_token(token), stored_hash)


def generate_token(nbytes: int = 16) -> str:
    return secrets.token_hex(nbytes)
