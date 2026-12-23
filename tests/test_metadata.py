"""Metadata provider tests: normalisation, rate limiting, caching, scoring."""

from __future__ import annotations

import asyncio
import datetime as dt

import pytest
from sqlalchemy import event

from trove.metadata import cache
from trove.metadata.base import score_match
from trove.metadata.hardcover import _match_from_book
from trove.metadata.mangaupdates import _match_from_record
from trove.metadata.ratelimit import DailyQuotaExceeded, TokenBucket


def test_score_match_prefers_exact_titles():
    assert score_match("Dune", "Dune") == 1.0
    assert score_match("Dune", "Dune Messiah") == pytest.approx(0.85)
    assert score_match("Dune", "Neuromancer") < 0.3
    # A matching author nudges an otherwise partial match over the line.
    assert score_match("Dune", "Dune Messiah", author_hit=True) > score_match(
        "Dune", "Dune Messiah"
    )


def test_score_match_ignores_punctuation_and_case():
    assert score_match("The Hitchhiker's Guide!", "the hitchhikers guide") == 1.0


def test_mangaupdates_normalisation_uses_completed_not_status_text():
    """`status` is free-form prose; only `completed` is machine-readable."""
    record = {
        "series_id": 15180124327,
        "title": "Solo Leveling",
        "description": "<p>A hunter.</p>",
        "year": "2018",
        "completed": True,
        "status": "200 Chapters + Prologue (Complete)\n15 Volumes (Complete)",
        "bayesian_rating": 8.47,
        "image": {"url": {"original": "https://cdn.example/i.jpg", "thumb": "https://x/t.jpg"}},
        "genres": [{"genre": "Action"}, {"genre": "Fantasy"}],
        "authors": [
            {"name": "Chugong", "type": "Author"},
            {"name": "DUBU", "type": "Artist"},
        ],
        "publishers": [{"publisher_name": "Daum", "type": "Original"}],
        "type": "Manhwa",
    }
    match = _match_from_record(record)

    assert match is not None
    assert match.remote_id == "15180124327"
    assert match.status == "completed"
    assert match.authors == ["Chugong"]
    assert match.artists == ["DUBU"]
    assert match.publisher == "Daum"
    assert match.tags == ["Action", "Fantasy"]
    assert match.cover_url == "https://cdn.example/i.jpg"
    assert match.description == "A hunter."
    assert match.published_at is not None and match.published_at.year == 2018
    assert match.extra["type"] == "Manhwa"


def test_mangaupdates_rejects_records_without_an_id():
    assert _match_from_record({"title": "No id"}) is None
    assert _match_from_record(None) is None


def test_hardcover_book_normalisation():
    book = {
        "id": 12345,
        "title": "A Memory Called Empire",
        "description": "Space opera.",
        "pages": 462,
        "release_date": "2019-03-26",
        "rating": 4.2,
        "cached_image": {"url": "https://img.example/cover.jpg"},
        "cached_contributors": [
            {"author": {"name": "Arkady Martine"}, "contribution": None},
            {"author": {"name": "Amy Landon"}, "contribution": "Narrator"},
        ],
        "cached_tags": {"Genre": [{"name": "Science Fiction"}]},
        "book_series": [{"position": 1, "series": {"id": 9, "name": "Teixcalaan"}}],
    }
    match = _match_from_book(book)

    assert match is not None
    assert match.remote_id == "12345"
    assert match.authors == ["Arkady Martine"]
    assert match.narrators == ["Amy Landon"]
    assert match.tags == ["Science Fiction"]
    assert match.series_name == "Teixcalaan"
    assert match.series_index == 1.0
    assert match.published_at is not None and match.published_at.year == 2019


async def test_token_bucket_allows_burst_then_throttles():
    bucket = TokenBucket(rate_per_minute=60, burst=3, name="test")
    start = asyncio.get_event_loop().time()
    for _ in range(3):
        await bucket.acquire()
    assert asyncio.get_event_loop().time() - start < 0.05  # burst is immediate

    await bucket.acquire()  # 4th must wait ~1s at 60/min
    assert asyncio.get_event_loop().time() - start >= 0.9


async def test_token_bucket_enforces_daily_limit():
    bucket = TokenBucket(rate_per_minute=6000, burst=10, daily_limit=2, name="test")
    await bucket.acquire()
    await bucket.acquire()
    assert bucket.remaining_today == 0
    with pytest.raises(DailyQuotaExceeded):
        await bucket.acquire()


async def test_cache_round_trip_and_negative_caching(session):
    await cache.put(session, "hardcover", "k1", {"title": "Dune"})
    assert await cache.get(session, "hardcover", "k1") == {"title": "Dune"}

    # A negative result is cached distinctly from a miss, so we stop re-asking.
    await cache.put(session, "hardcover", "k2", None)
    assert await cache.get(session, "hardcover", "k2") is None
    assert cache.is_miss(await cache.get(session, "hardcover", "k3"))


async def test_cache_expiry_is_honoured(session):
    from trove.models import MetadataCache

    now = dt.datetime.now(dt.UTC)
    session.add(
        MetadataCache(
            provider="hardcover",
            cache_key="stale",
            payload='{"title": "old"}',
            fetched_at=now - dt.timedelta(days=90),
            expires_at=now - dt.timedelta(days=1),
        )
    )
    await session.flush()
    assert cache.is_miss(await cache.get(session, "hardcover", "stale"))


def test_cache_key_hashes_long_inputs():
    short = cache.make_key("search", "dune")
    assert short == "search|dune"
    long_key = cache.make_key("search", "x" * 900)
    assert len(long_key) == 64  # sha256 hex


async def test_lookups_leave_the_database_free(session):
    """Asking one provider after another must not hold SQLite's only writer."""
    began = []
    event.listen(session.bind.sync_engine, "before_cursor_execute",
                 lambda _c, _cur, sql, *_: began.append(sql) if sql.startswith(("INSERT", "UPDATE", "DELETE")) else None)
    await cache.put(session, "p", "a", {"n": 1})
    await cache.put(session, "p", "a", {"n": 2})
    await cache.put(session, "p", "b", None)
    assert await cache.get(session, "p", "a") == {"n": 2}
    assert await cache.get(session, "p", "b") is None
    assert began == []
    await session.commit()
    assert len(began) >= 1
    assert await cache.get(session, "p", "a") == {"n": 2}
