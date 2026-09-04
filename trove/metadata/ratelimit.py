"""Async token bucket with an additional daily ceiling.

Hardcover's free plan is 5,000 requests/day with a burst of 10 and a refill of
60/min. A first scan of a few thousand books would exhaust the daily budget in
minutes and then every request 429s for the rest of the day, so throttling here is
a correctness requirement, not an optimisation.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging

log = logging.getLogger(__name__)


class DailyQuotaExceeded(RuntimeError):
    """Raised instead of blocking for hours. Callers fall back to cached data."""


class TokenBucket:
    def __init__(
        self,
        rate_per_minute: int,
        burst: int,
        daily_limit: int | None = None,
        name: str = "bucket",
    ) -> None:
        self.rate_per_second = max(rate_per_minute, 1) / 60.0
        self.capacity = float(max(burst, 1))
        self.daily_limit = daily_limit
        self.name = name
        self._tokens = self.capacity
        self._updated = asyncio.get_event_loop().time() if _loop_running() else 0.0
        self._lock = asyncio.Lock()
        self._day = _today()
        self._used_today = 0

    async def acquire(self, tokens: float = 1.0) -> None:
        async with self._lock:
            self._roll_day()
            if self.daily_limit is not None and self._used_today >= self.daily_limit:
                raise DailyQuotaExceeded(
                    f"{self.name}: daily limit of {self.daily_limit} requests reached"
                )
            while True:
                self._refill()
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    self._used_today += 1
                    return
                deficit = tokens - self._tokens
                wait = deficit / self.rate_per_second
                log.debug("%s: throttling %.2fs", self.name, wait)
                await asyncio.sleep(wait)

    def _refill(self) -> None:
        now = asyncio.get_event_loop().time()
        if self._updated == 0.0:
            self._updated = now
            return
        elapsed = now - self._updated
        self._updated = now
        self._tokens = min(self.capacity, self._tokens + elapsed * self.rate_per_second)

    def _roll_day(self) -> None:
        today = _today()
        if today != self._day:
            self._day = today
            self._used_today = 0

    @property
    def used_today(self) -> int:
        self._roll_day()
        return self._used_today

    @property
    def remaining_today(self) -> int | None:
        if self.daily_limit is None:
            return None
        return max(0, self.daily_limit - self.used_today)


def _today() -> dt.date:
    return dt.datetime.now(dt.UTC).date()


def _loop_running() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True
