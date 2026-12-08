"""KOReader book folders: an old saved "flat" becomes "series"

Saving any KOReader setting used to store every setting, defaults included, so
accounts that never picked a folder layout kept the old default ("flat") after
the default became "series" (Series/<title>/, Standalone/).

Revision ID: 0028_koreader_folder_series
Revises: 0027_alias_owner
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0028_koreader_folder_series"
down_revision: str | None = "0027_alias_owner"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, preferences FROM users WHERE preferences LIKE '%flat%'")).fetchall()
    for uid, raw in rows:
        try:
            data = json.loads(raw or "{}") or {}
        except ValueError:
            continue
        ko = data.get("koreader")
        if isinstance(ko, dict) and ko.get("folder") == "flat":
            ko["folder"] = "series"
            conn.execute(sa.text("UPDATE users SET preferences = :p WHERE id = :i"), {"p": json.dumps(data), "i": uid})


def downgrade() -> None:
    pass
