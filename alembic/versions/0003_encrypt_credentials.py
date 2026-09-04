"""Encrypt stored credentials; hash Kobo sync tokens

Data migration, not just a schema change:

* provider_connections.credentials and user_integrations.access_token are
  rewritten as ciphertext in place.
* kobo_devices.sync_token becomes sync_token_hash. This is one-way and
  deliberate: the token is only ever verified, never read back, so the plaintext
  has no further use. Registered devices keep working because the incoming token
  hashes to the same value.

Downgrade restores the schema and decrypts the provider credentials, but cannot
recover Kobo tokens — affected devices must be re-registered. That is stated
plainly rather than silently leaving unusable rows behind.

Revision ID: 0003_encrypt_credentials
Revises: 1d3a67aab16e
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_encrypt_credentials"
down_revision: str | None = "1d3a67aab16e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _encrypt(value):  # noqa: ANN001
    from trove.crypto import encrypt, is_encrypted

    if value is None or value == "" or is_encrypted(value):
        return value
    return encrypt(value)


def _decrypt(value):  # noqa: ANN001
    from trove.crypto import decrypt

    return decrypt(value)


def _rewrite(table: str, column: str, transform) -> None:  # noqa: ANN001
    conn = op.get_bind()
    rows = conn.execute(sa.text(f"SELECT id, {column} FROM {table}")).fetchall()
    for row_id, value in rows:
        new = transform(value)
        if new != value:
            conn.execute(
                sa.text(f"UPDATE {table} SET {column} = :v WHERE id = :i"),
                {"v": new, "i": row_id},
            )


def upgrade() -> None:
    _rewrite("provider_connections", "credentials", _encrypt)
    _rewrite("user_integrations", "access_token", _encrypt)

    conn = op.get_bind()
    # Add the hash column nullable, backfill, then enforce. SQLite cannot add a
    # NOT NULL column to a populated table in one step.
    with op.batch_alter_table("kobo_devices") as batch:
        batch.add_column(sa.Column("sync_token_hash", sa.String(length=64), nullable=True))

    for device_id, token in conn.execute(
        sa.text("SELECT id, sync_token FROM kobo_devices")
    ).fetchall():
        conn.execute(
            sa.text("UPDATE kobo_devices SET sync_token_hash = :h WHERE id = :i"),
            {"h": hashlib.sha256((token or "").encode()).hexdigest(), "i": device_id},
        )

    with op.batch_alter_table("kobo_devices") as batch:
        batch.alter_column("sync_token_hash", existing_type=sa.String(length=64), nullable=False)
        batch.drop_index("ix_kobo_devices_sync_token")
        batch.drop_column("sync_token")
        batch.create_index("ix_kobo_devices_sync_token_hash", ["sync_token_hash"], unique=True)


def downgrade() -> None:
    _rewrite("provider_connections", "credentials", _decrypt)
    _rewrite("user_integrations", "access_token", _decrypt)

    # Kobo tokens are unrecoverable by design; the column comes back empty and
    # devices must be re-registered.
    with op.batch_alter_table("kobo_devices") as batch:
        batch.add_column(sa.Column("sync_token", sa.String(length=64), nullable=True))
        batch.drop_index("ix_kobo_devices_sync_token_hash")
        batch.drop_column("sync_token_hash")
        batch.create_index("ix_kobo_devices_sync_token", ["sync_token"], unique=True)
