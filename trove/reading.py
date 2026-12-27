"""What each reading status means, and how it changes as someone reads.

Books and audiobooks have all of them. Comics and podcasts keep to the plain ones.
"""

from __future__ import annotations

import datetime as dt

from trove.models import MediaType, ReadingProgress, ReadStatus

IN_PROGRESS = (ReadStatus.READING, ReadStatus.REREADING)
DONE = (ReadStatus.FINISHED, ReadStatus.SKIMMED)
# Finished at least once. A book being read again was still finished on its date.
FINISHED_ONCE = (*DONE, ReadStatus.REREADING)

# Past this, a book counts as finished. Ebooks rarely reach a true 100% because
# the back matter (index, ads) is part of the file.
FINISHED_AT = 97.0
# Leafing back through the end of a finished book isn't reading it again.
STILL_AT_THE_END = 90.0

_CAN_BE_REREAD = (MediaType.BOOK, MediaType.AUDIOBOOK)


def finish(p: ReadingProgress, now: dt.datetime | None) -> None:
    """Finished, now, unless it already was: then it keeps its date."""
    if p.status not in DONE or p.finished_at is None:
        p.finished_at = now
    p.status = ReadStatus.FINISHED
    p.started_at = p.started_at or now


def read_on(p: ReadingProgress, media: MediaType, now: dt.datetime | None) -> None:
    """Something was read: under way, or again when it had been finished before."""
    p.started_at = p.started_at or now
    if media in _CAN_BE_REREAD:
        if p.status in DONE:
            if (p.percent or 0) >= STILL_AT_THE_END:
                return
            p.status, p.started_at = ReadStatus.REREADING, now
        if p.status == ReadStatus.REREADING:
            return
    p.status = ReadStatus.READING


def moved(p: ReadingProgress, media: MediaType, now: dt.datetime | None) -> None:
    """The place changed: finished near the end, else under way."""
    if (p.percent or 0) >= FINISHED_AT:
        finish(p, now)
    elif (p.percent or 0) > 0:
        read_on(p, media, now)


def choose(p: ReadingProgress, status: ReadStatus, now: dt.datetime) -> None:
    """Someone picked this status themselves."""
    was_done = p.status in DONE or (p.percent or 0) >= FINISHED_AT
    if status == ReadStatus.FINISHED:
        finish(p, now)
        p.percent = 100.0
    elif status == ReadStatus.SKIMMED:
        finish(p, now)
        p.status = status
    elif status == ReadStatus.UNREAD:
        p.status, p.percent, p.page, p.locator, p.audio_position_seconds = status, 0.0, 0, None, None
        p.started_at = p.finished_at = None
    elif status == ReadStatus.REREADING:
        if was_done:  # from the beginning
            p.percent, p.page, p.locator, p.audio_position_seconds = 0.0, 0, None, None
            p.started_at = now
        p.status, p.started_at = status, p.started_at or now
    elif status == ReadStatus.READING:
        if was_done:  # the place is kept; what's left of the 100% isn't true any more
            p.percent = 0.0
        p.status, p.started_at = status, p.started_at or now
    else:
        p.status = status
