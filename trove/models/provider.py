"""Instance-level metadata provider connections.

Trove ships with provider *integrations*, not provider *credentials*. Nothing is
connected out of the box and no provider is contacted until the operator of this
particular instance plugs one in — so a fresh install, a scan, and the container
build are all completely offline with respect to third parties.

Two scopes exist, deliberately:

* `ProviderConnection` (here) is per instance. It decides whether a provider is
  available at all, and holds instance-wide credentials where the provider needs
  them for catalog lookups.
* `UserIntegration` is per person, and is what personal reading sync uses —
  reading status belongs to an account, not to a server.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from trove.models.base import Base, TimestampMixin


class ProviderConnection(Base, TimestampMixin):
    __tablename__ = "provider_connections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Matches a ProviderSpec.name in trove/metadata/providers.py.
    provider: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # JSON object of the provider's declared credential fields.
    #
    # Stored as plain text. These are third-party API tokens, so treat the Trove
    # database as a secret: keep the data volume off world-readable storage and
    # out of backups you would not treat as sensitive.
    # TODO: encrypt at rest with a key derived from TROVE_SECRET_KEY. Deferred
    # because rotating that key would then silently invalidate every stored
    # credential, which needs a migration path before it is safe to enable.
    credentials: Mapped[str | None] = mapped_column(Text)

    # Non-secret provider options (JSON), e.g. preferred language.
    options: Mapped[str | None] = mapped_column(Text)

    # Filled by the "test connection" step so the UI can show who is linked.
    account_label: Mapped[str | None] = mapped_column(String(128))
    last_verified_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
