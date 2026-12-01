"""Login throttling: too many failed attempts from one address or against one
account lock that key out for a while (in memory, per process)."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException

WINDOW = 15 * 60  # seconds
MAX_FAILURES = 10

_failures: dict[str, deque[float]] = defaultdict(deque)


def _recent(key: str) -> deque[float]:
    q = _failures[key]
    cutoff = time.time() - WINDOW
    while q and q[0] < cutoff:
        q.popleft()
    return q


def check(*keys: str) -> None:
    """Raise 429 if any key is locked out."""
    for key in keys:
        if key and len(_recent(key)) >= MAX_FAILURES:
            raise HTTPException(429, "Too many failed sign-in attempts. Try again in 15 minutes.",
                                headers={"Retry-After": str(WINDOW)})


def failed(*keys: str) -> None:
    now = time.time()
    for key in keys:
        if key:
            _recent(key).append(now)


def succeeded(*keys: str) -> None:
    for key in keys:
        _failures.pop(key, None)


def client_ip(request) -> str:
    return f"ip:{request.client.host if request and request.client else '?'}"
