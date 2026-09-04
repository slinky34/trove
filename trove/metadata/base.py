"""Provider-neutral shapes.

Providers return `MetadataMatch`; the enrichment service decides what to apply.
Keeping providers free of ORM objects means a new provider is one file.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(slots=True)
class MetadataMatch:
    provider: str
    remote_id: str
    title: str
    confidence: float = 0.0  # 0..1; the enricher refuses to apply low-confidence hits
    subtitle: str | None = None
    description: str | None = None
    authors: list[str] = field(default_factory=list)
    artists: list[str] = field(default_factory=list)
    narrators: list[str] = field(default_factory=list)
    series_name: str | None = None
    series_index: float | None = None
    publisher: str | None = None
    published_at: dt.datetime | None = None
    language: str | None = None
    isbn13: str | None = None
    page_count: int | None = None
    duration_seconds: float | None = None
    tags: list[str] = field(default_factory=list)
    cover_url: str | None = None
    rating: float | None = None
    status: str | None = None  # ongoing/completed, for series
    extra: dict = field(default_factory=dict)


class ProviderError(RuntimeError):
    """Provider was reachable but could not answer. Callers degrade gracefully."""


class ProviderUnavailable(ProviderError):
    """Network failure, auth failure, or quota exhaustion."""


class MetadataProvider(Protocol):
    name: str

    async def search(
        self, title: str, author: str | None = None, limit: int = 5
    ) -> list[MetadataMatch]: ...
    async def get(self, remote_id: str) -> MetadataMatch | None: ...


def score_match(query_title: str, candidate_title: str, author_hit: bool = False) -> float:
    """Cheap similarity used to decide whether a match is safe to auto-apply.

    Deliberately conservative: a wrong cover and blurb on someone's library is
    more annoying than a missing one, so the enricher only auto-applies >= 0.75.
    """
    a, b = _norm(query_title), _norm(candidate_title)
    if not a or not b:
        return 0.0
    if a == b:
        base = 1.0
    elif a in b or b in a:
        base = 0.85
    else:
        tokens_a, tokens_b = set(a.split()), set(b.split())
        if not tokens_a or not tokens_b:
            return 0.0
        base = len(tokens_a & tokens_b) / len(tokens_a | tokens_b)
    return min(1.0, base + (0.1 if author_hit else 0.0))


# Apostrophes are dropped rather than replaced with a space, so "Hitchhiker's"
# and "Hitchhikers" normalise identically. Every other separator becomes a space.
_APOSTROPHES = "'\u2019\u02bc\u00b4`"


def _norm(value: str) -> str:
    stripped = "".join(c for c in value if c not in _APOSTROPHES)
    keep = [c.lower() if c.isalnum() else " " for c in stripped]
    return " ".join("".join(keep).split())
