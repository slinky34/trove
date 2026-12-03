"""Re-derive sort titles that no longer match their book's title

Before 0.22.1, changing a title (Find metadata, or Edit) kept the old sort
title, so renamed books stayed where their old name filed them in A–Z order.
A sort title that is just the title rearranged ("Hobbit, The", "Hobbit") is
kept; anything else is rebuilt from the title.

Revision ID: 0020_fix_sort_titles
Revises: 0019_series_links
"""

from __future__ import annotations

import re
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0020_fix_sort_titles"
down_revision: str | None = "0019_series_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ARTICLES = ("the ", "a ", "an ")


def _core(text: str) -> str:
    t = (text or "").lower().strip()
    t = re.sub(r",\s*(the|a|an)$", "", t)
    for a in _ARTICLES:
        if t.startswith(a):
            t = t[len(a):]
    return re.sub(r"[^0-9a-z]+", "", t)


def _sort_for(title: str) -> str:
    lowered = title.lower()
    for a in _ARTICLES:
        if lowered.startswith(a):
            return title[len(a):].strip()
    return title.strip()


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, title, sort_title FROM items WHERE media_type IN ('BOOK', 'AUDIOBOOK')")).fetchall()
    stale = [(r[0], r[1]) for r in rows if r[1] and _core(r[1]) != _core(r[2] or "")]
    for item_id, title in stale:
        bind.execute(sa.text("UPDATE items SET sort_title = :s WHERE id = :i"),
                     {"s": _sort_for(title)[:1024], "i": item_id})


def downgrade() -> None:
    pass
