"""Credential encryption at rest.

Covers the three properties that matter: a stored credential is unreadable
without the key, the data is genuinely ciphertext in the database (not just
wrapped in Python), and keys can be rotated without downtime or data loss.
"""

from __future__ import annotations

import json
import os
import stat

import pytest
from sqlalchemy import text

from trove.crypto import (
    PREFIX,
    CredentialDecryptionError,
    decrypt,
    encrypt,
    generate_key,
    hash_token,
    is_encrypted,
    reset_cipher_cache,
    token_matches,
)


@pytest.fixture
def managed_key(monkeypatch, settings):
    """Run with an explicit key, the recommended production configuration."""
    from trove.config import get_settings

    key = generate_key()
    monkeypatch.setenv("TROVE_ENCRYPTION_KEYS", key)
    get_settings.cache_clear()
    reset_cipher_cache()
    yield key
    get_settings.cache_clear()
    reset_cipher_cache()


def test_round_trip(managed_key):
    secret = "hc_pat_abcdef123456"
    blob = encrypt(secret)
    assert blob != secret
    assert is_encrypted(blob)
    assert secret not in blob
    assert decrypt(blob) == secret


def test_ciphertext_is_non_deterministic(managed_key):
    """Fernet includes a random IV, so identical plaintext must not produce
    identical ciphertext — otherwise equal tokens would be visibly equal."""
    assert encrypt("same") != encrypt("same")
    assert decrypt(encrypt("same")) == "same"


def test_empty_and_none_pass_through(managed_key):
    assert encrypt(None) is None
    assert decrypt(None) is None
    assert encrypt("") == ""
    assert decrypt("") == ""


def test_a_different_key_cannot_decrypt(managed_key, monkeypatch):
    from trove.config import get_settings

    blob = encrypt("top-secret")

    monkeypatch.setenv("TROVE_ENCRYPTION_KEYS", generate_key())
    get_settings.cache_clear()
    reset_cipher_cache()

    with pytest.raises(CredentialDecryptionError):
        decrypt(blob)


def test_tampered_ciphertext_is_rejected(managed_key):
    """Fernet is authenticated, so a flipped byte must fail rather than decrypt
    to something unexpected."""
    blob = encrypt("top-secret")
    body = list(blob[len(PREFIX) :])
    body[10] = "A" if body[10] != "A" else "B"
    tampered = PREFIX + "".join(body)
    with pytest.raises(CredentialDecryptionError):
        decrypt(tampered)


def test_legacy_plaintext_is_still_readable(managed_key):
    """Upgrading must not lock anyone out of integrations written before
    encryption existed."""
    assert decrypt("plain-old-token") == "plain-old-token"
    assert is_encrypted("plain-old-token") is False


def test_rotation_decrypts_with_an_old_key_and_writes_with_the_new(managed_key, monkeypatch):
    from trove.config import get_settings

    old_blob = encrypt("written-under-the-old-key")
    old_key = managed_key
    new_key = generate_key()

    # Both keys configured, new one first: this is the state during a rotation.
    monkeypatch.setenv("TROVE_ENCRYPTION_KEYS", f"{new_key},{old_key}")
    get_settings.cache_clear()
    reset_cipher_cache()

    assert decrypt(old_blob) == "written-under-the-old-key"
    fresh = encrypt("written-under-the-new-key")

    # Once the old key is retired, values written with the new key still work...
    monkeypatch.setenv("TROVE_ENCRYPTION_KEYS", new_key)
    get_settings.cache_clear()
    reset_cipher_cache()
    assert decrypt(fresh) == "written-under-the-new-key"
    # ...and anything not re-encrypted is now unreadable, which is exactly why
    # `trove rotate-credentials` exists as a step in the procedure.
    with pytest.raises(CredentialDecryptionError):
        decrypt(old_blob)


def test_arbitrary_passphrases_are_accepted(monkeypatch, settings):
    """Operators paste `openssl rand -base64 32`, not a Fernet key."""
    from trove.config import get_settings

    monkeypatch.setenv("TROVE_ENCRYPTION_KEYS", "a-long-random-passphrase-from-openssl")
    get_settings.cache_clear()
    reset_cipher_cache()
    assert decrypt(encrypt("value")) == "value"
    get_settings.cache_clear()
    reset_cipher_cache()


def test_generated_keyfile_is_private(settings, monkeypatch):
    """Without a managed key one is written to the data dir; it must not be
    readable by other users on the host."""
    from trove.config import get_settings
    from trove.crypto import KEYFILE_NAME

    monkeypatch.delenv("TROVE_ENCRYPTION_KEYS", raising=False)
    get_settings.cache_clear()
    reset_cipher_cache()

    assert decrypt(encrypt("value")) == "value"
    keyfile = get_settings().data_dir / KEYFILE_NAME
    assert keyfile.is_file()
    assert stat.S_IMODE(os.stat(keyfile).st_mode) == 0o600

    reset_cipher_cache()


# -- storage-level checks --------------------------------------------------


async def test_provider_credentials_are_ciphertext_in_the_database(session, managed_key):
    """The point of the exercise: read the raw column and confirm the token is
    not sitting there in the clear."""
    from trove.metadata.providers import HARDCOVER, ProviderRegistry

    registry = ProviderRegistry(session)
    await registry.connect(HARDCOVER.name, {"access_token": "hc_pat_SUPERSECRET"})
    await session.commit()

    raw = await session.scalar(text("SELECT credentials FROM provider_connections LIMIT 1"))
    assert raw.startswith(PREFIX)
    assert "SUPERSECRET" not in raw

    # ...and it still round-trips through the ORM.
    assert (await registry.credentials(HARDCOVER.name))["access_token"] == "hc_pat_SUPERSECRET"
    assert json.loads(decrypt(raw))["access_token"] == "hc_pat_SUPERSECRET"


async def test_user_integration_token_is_ciphertext_in_the_database(session, managed_key):
    from sqlalchemy import select

    from trove.models import User, UserIntegration
    from trove.security import hash_password

    user = User(username="alice", password_hash=hash_password("x" * 12))
    session.add(user)
    await session.flush()
    session.add(
        UserIntegration(user_id=user.id, provider="hardcover", access_token="user_SECRET_tok")
    )
    await session.commit()

    raw = await session.scalar(text("SELECT access_token FROM user_integrations LIMIT 1"))
    assert raw.startswith(PREFIX)
    assert "SECRET" not in raw

    loaded = await session.scalar(select(UserIntegration))
    assert loaded.access_token == "user_SECRET_tok"


# -- Kobo sync tokens are hashed, not encrypted ----------------------------


def test_token_hashing_is_stable_and_comparable():
    token = "0123456789abcdef0123456789abcdef"
    assert hash_token(token) == hash_token(token)
    assert len(hash_token(token)) == 64
    assert token not in hash_token(token)
    assert token_matches(token, hash_token(token))
    assert not token_matches("wrong", hash_token(token))


async def test_kobo_device_stores_only_a_hash(session):
    """A Kobo token is verified, never read back, so the database should hold
    something useless to an attacker even if they have the encryption key."""
    from trove.crypto import generate_token
    from trove.models import KoboDevice, User
    from trove.security import hash_password

    user = User(username="bob", password_hash=hash_password("x" * 12))
    session.add(user)
    await session.flush()

    token = generate_token()
    session.add(KoboDevice(user_id=user.id, name="Clara", sync_token_hash=hash_token(token)))
    await session.commit()

    raw = await session.scalar(text("SELECT sync_token_hash FROM kobo_devices LIMIT 1"))
    assert raw == hash_token(token)
    assert token not in raw
    # The plaintext column is gone entirely.
    columns = [
        r[1] for r in (await session.execute(text("PRAGMA table_info(kobo_devices)"))).all()
    ]
    assert "sync_token" not in columns
    assert "sync_token_hash" in columns


async def test_a_lost_key_degrades_instead_of_breaking_the_instance(
    session, managed_key, monkeypatch
):
    """Losing the key must not make the settings page unreachable.

    Raising on load would fail every query touching the table — including the
    one the operator needs in order to disconnect and reconnect the integration.
    """
    from trove.config import get_settings
    from trove.metadata.providers import HARDCOVER, ProviderRegistry

    registry = ProviderRegistry(session)
    await registry.connect(HARDCOVER.name, {"access_token": "hc_pat_LOST"})
    await session.commit()
    session.expunge_all()

    monkeypatch.setenv("TROVE_ENCRYPTION_KEYS", generate_key())
    get_settings.cache_clear()
    reset_cipher_cache()

    # Listing still works...
    states = await ProviderRegistry(session).states()
    hardcover = next(s for s in states if s.spec.name == HARDCOVER.name)

    # ...and says plainly what is wrong, rather than "not connected".
    assert hardcover.undecryptable is True
    assert hardcover.usable is False
    assert "could not be decrypted" in (hardcover.last_error or "")

    get_settings.cache_clear()
    reset_cipher_cache()


async def test_undecryptable_credentials_can_be_replaced(session, managed_key, monkeypatch):
    """The recovery path: reconnecting with a fresh token must just work."""
    from trove.config import get_settings
    from trove.metadata.providers import HARDCOVER, ProviderRegistry

    await ProviderRegistry(session).connect(HARDCOVER.name, {"access_token": "old"})
    await session.commit()
    session.expunge_all()

    monkeypatch.setenv("TROVE_ENCRYPTION_KEYS", generate_key())
    get_settings.cache_clear()
    reset_cipher_cache()

    registry = ProviderRegistry(session)
    await registry.connect(HARDCOVER.name, {"access_token": "replacement"})
    await session.commit()

    assert await registry.hardcover_token() == "replacement"
    assert (await registry.state(HARDCOVER.name)).undecryptable is False

    get_settings.cache_clear()
    reset_cipher_cache()
