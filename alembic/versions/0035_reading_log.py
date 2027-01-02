"""The reading log: books here and elsewhere, each time through them, and a journal

Revision ID: 0035_reading_log
Revises: 0034_home_libraries
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0035_reading_log"
down_revision: str | None = "0034_home_libraries"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamps = [sa.Column(c, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)
              for c in ("created_at", "updated_at")]
    books = op.create_table(
        "log_books",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("items.id", ondelete="SET NULL")),
        sa.Column("title", sa.String(1024), nullable=False),
        sa.Column("authors", sa.Text()),
        sa.Column("isbn13", sa.String(20)),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("page_count", sa.Integer()),
        sa.Column("duration_seconds", sa.Float()),
        sa.Column("published_year", sa.Integer()),
        sa.Column("series_name", sa.String(512)),
        sa.Column("series_index", sa.Float()),
        sa.Column("genres", sa.Text()),
        sa.Column("cover_path", sa.String(512)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("percent", sa.Float(), nullable=False),
        sa.Column("page", sa.Integer()),
        sa.Column("rating", sa.Float()),
        sa.Column("review", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("notes", sa.Text()),
        sa.Column("moods", sa.Text()),
        sa.Column("pace", sa.String(16)),
        sa.Column("driven", sa.String(16)),
        sa.Column("traits", sa.Text()),
        sa.Column("warnings", sa.Text()),
        sa.Column("queue", sa.Integer()),
        *stamps,
        sa.UniqueConstraint("user_id", "item_id", name="uq_log_books_user_id"),
    )
    for column in ("user_id", "item_id", "isbn13", "status", "finished_at"):
        op.create_index(f"ix_log_books_{column}", "log_books", [column])
    reads = op.create_table(
        "log_reads",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("book_id", sa.Integer(), sa.ForeignKey("log_books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("started_on", sa.Date()),
        sa.Column("ended_on", sa.Date()),
        sa.Column("outcome", sa.String(16), nullable=False),
    )
    op.create_index("ix_log_reads_book_id", "log_reads", ["book_id"])
    op.create_index("ix_log_reads_ended_on", "log_reads", ["ended_on"])
    op.create_table(
        "log_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("book_id", sa.Integer(), sa.ForeignKey("log_books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("percent", sa.Float()),
        sa.Column("page", sa.Integer()),
        sa.Column("note", sa.Text()),
    )
    op.create_index("ix_log_entries_book_id", "log_entries", ["book_id"])
    _fill(op.get_bind(), books, reads)


def _fill(conn, books, reads) -> None:
    """Everyone's reading so far. Statuses and media types are stored by name ("FINISHED")."""
    when = sa.DateTime(timezone=True)
    progress = sa.table("reading_progress", *(sa.column(c) for c in (
        "user_id", "item_id", "status", "percent", "page", "rating", "review")),
        sa.column("started_at", when), sa.column("finished_at", when))
    items = sa.table("items", *(sa.column(c) for c in (
        "id", "title", "isbn13", "media_type", "duration_seconds", "series_id", "series_index")),
        sa.column("published_at", when))
    series = sa.table("series", sa.column("id"), sa.column("name"))
    credits = sa.table("item_credits", *(sa.column(c) for c in ("item_id", "author_id", "role", "position")))
    authors = sa.table("authors", sa.column("id"), sa.column("name"))
    tags = sa.table("tags", sa.column("id"), sa.column("name"), sa.column("kind"))
    tagged = sa.table("item_tags", sa.column("item_id"), sa.column("tag_id"))

    def day(at):
        if at is None:
            return None
        return (at if at.tzinfo else at.replace(tzinfo=dt.UTC)).astimezone().date()

    rows = conn.execute(
        sa.select(progress, items.c.title, items.c.isbn13, items.c.media_type, items.c.duration_seconds,
                  items.c.series_index, items.c.published_at, series.c.name.label("series_name"))
        .join(items, items.c.id == progress.c.item_id).outerjoin(series, series.c.id == items.c.series_id)
        .where(items.c.media_type.in_(("BOOK", "AUDIOBOOK")),
               sa.or_(progress.c.status != "UNREAD", progress.c.rating.is_not(None), progress.c.review.is_not(None)))
        .order_by(progress.c.user_id, progress.c.item_id)
    ).mappings().all()
    for r in rows:
        names = conn.execute(sa.select(authors.c.name).join(credits, credits.c.author_id == authors.c.id).where(
            credits.c.item_id == r["item_id"], credits.c.role.in_(("author", "writer"))).order_by(credits.c.position)
        ).scalars().all()
        genres = conn.execute(sa.select(tags.c.name).join(tagged, tagged.c.tag_id == tags.c.id).where(
            tagged.c.item_id == r["item_id"], tags.c.kind == "genre")).scalars().all()
        book = conn.execute(sa.insert(books).values(
            user_id=r["user_id"], item_id=r["item_id"], title=r["title"], authors=json.dumps(list(dict.fromkeys(names))),
            isbn13=r["isbn13"], format="audiobook" if r["media_type"] == "AUDIOBOOK" else "ebook",
            duration_seconds=r["duration_seconds"], genres=json.dumps(list(genres)),
            published_year=r["published_at"].year if r["published_at"] else None,
            series_name=r["series_name"], series_index=r["series_index"],
            **{c: r[c] for c in ("status", "percent", "page", "rating", "review", "started_at", "finished_at")},
        )).inserted_primary_key[0]
        began, ended = day(r["started_at"]), day(r["finished_at"])
        times = []
        if r["status"] in ("FINISHED", "SKIMMED", "REREADING") and ended:
            again = r["status"] == "REREADING"
            times.append({"started_on": None if again or not began else min(began, ended), "ended_on": ended,
                          "outcome": "finished"})
        if r["status"] in ("READING", "REREADING"):
            times.append({"started_on": began, "ended_on": None, "outcome": "reading"})
        for t in times:
            conn.execute(sa.insert(reads).values(book_id=book, **t))


def downgrade() -> None:
    op.drop_table("log_entries")
    op.drop_table("log_reads")
    op.drop_table("log_books")
