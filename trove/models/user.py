"""Accounts, per-user provider links, and Kobo device registrations."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from trove.crypto import EncryptedText
from trove.models.base import Base, TimestampMixin


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(128))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_login_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # JSON blob of per-user UI preferences: dashboard layout, player settings.
    preferences: Mapped[str | None] = mapped_column(Text)
    # KOReader sync. KOReader sends md5(password) as its key, so the key it will
    # send is what gets hashed and stored (argon2), never the account password.
    kosync_username: Mapped[str | None] = mapped_column(String(64), unique=True)
    kosync_key_hash: Mapped[str | None] = mapped_column(Text)
    # Requests: a non-admin's requests wait for approval unless this is set.
    auto_approve_requests: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # JSON list of library ids this user may see; NULL = every library. Admins see all.
    library_ids: Mapped[str | None] = mapped_column(Text)
    # JSON {"download": bool, "upload": bool, "request": bool}.
    permissions: Mapped[str | None] = mapped_column(Text)
    # Bumped on password change/reset: tokens carry it, older ones stop working.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Someone else set the password (an admin): they pick their own before anything else works.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    # OpenID Connect `sub` (issuer-scoped) for single sign-on users.
    oidc_subject: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)

    integrations: Mapped[list[UserIntegration]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    kobo_devices: Mapped[list[KoboDevice]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class Invite(Base, TimestampMixin):
    """A sign-up link for one person. A used one stays, to say who came with it."""

    __tablename__ = "invites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    note: Mapped[str | None] = mapped_column(String(128))
    # JSON of the Users → Access choices the new account starts with.
    access: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # The username of whoever signed up with it. Usernames never change.
    used_by: Mapped[str | None] = mapped_column(String(64))
    used_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class UserIntegration(Base, TimestampMixin):
    """A user's credentials for an external service, e.g. their Hardcover PAT.

    Tokens are per-user rather than server-wide because Hardcover reading status is
    personal: syncing everyone's progress through one account would be wrong.
    """

    __tablename__ = "user_integrations"
    __table_args__ = (UniqueConstraint("user_id", "provider"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)  # "hardcover"
    # Encrypted at rest; plain text in Python. See trove/crypto.py.
    access_token: Mapped[str] = mapped_column(EncryptedText, nullable=False)
    remote_user_id: Mapped[str | None] = mapped_column(String(64))
    remote_username: Mapped[str | None] = mapped_column(String(128))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Push local reading progress out to the provider, not just pull metadata.
    sync_progress: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_sync_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    # Tracking: JSON list of library ids to sync from; null = every library.
    library_ids: Mapped[str | None] = mapped_column(Text)

    user: Mapped[User] = relationship(back_populates="integrations")


class TrackingExclusion(Base, TimestampMixin):
    """A book or series a user keeps out of every tracker (Hardcover, StoryGraph,
    AniList, MangaUpdates)."""

    __tablename__ = "tracking_exclusions"
    __table_args__ = (UniqueConstraint("user_id", "item_id", "series_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), index=True)
    series_id: Mapped[int | None] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), index=True)


class KoboDevice(Base, TimestampMixin):
    """One registered Kobo e-reader.

    The sync token is the secret embedded in the API URL the user pastes into
    the device; it authenticates every /kobo/<token>/... request on its own.

    Only its SHA-256 is stored. The token is shown once, at registration, and is
    never needed again in cleartext — we only ever check an incoming one — so
    hashing is strictly better than encrypting it: the stored form is useless to
    an attacker even if they also hold the encryption key, and it stays
    indexable for the per-request lookup.
    """

    __tablename__ = "kobo_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    sync_token_hash: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    device_id: Mapped[str | None] = mapped_column(String(128))
    device_model: Mapped[str | None] = mapped_column(String(64))
    firmware_version: Mapped[str | None] = mapped_column(String(32))
    # Kobo's sync is incremental: the device sends back the continuation token we
    # gave it last time, and we only return what changed since.
    last_sync_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    user: Mapped[User] = relationship(back_populates="kobo_devices")


class ApiKey(Base, TimestampMixin):
    """A personal key for third-party apps and scripts.

    Works anywhere a sign-in does (Bearer header, X-Api-Key, or as the password
    in OPDS apps), so an app never needs the account password. Only a SHA-256
    of the key is stored: keys are long random strings, and the plain key is
    shown once, when it is made.
    """

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # First characters of the key, to tell keys apart in the list.
    prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    last_used_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Scope: a read-only key can't change anything; library_ids (JSON list)
    # narrows what the key sees to those libraries.
    read_only: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="0")
    library_ids: Mapped[str | None] = mapped_column(Text)
    # SHA-256 of md5(key): KOReader's Progress sync sends md5(password), so a
    # key can be used as the sync password without Trove keeping the key.
    sync_digest: Mapped[str | None] = mapped_column(String(64), index=True)
