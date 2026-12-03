"""Parser contract shared by every media format.

A parser's only job is: given a path, return what the *file itself* claims about
its content. It never touches the database and never calls the network — that
keeps parsers pure and trivially testable, and lets the scanner decide how to
reconcile file metadata against provider metadata.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass(slots=True)
class Credit:
    name: str
    role: str = "author"


@dataclass(slots=True)
class ParsedMedia:
    """Format-agnostic result of reading one file."""

    title: str
    sort_title: str | None = None
    subtitle: str | None = None
    description: str | None = None
    credits: list[Credit] = field(default_factory=list)
    series_name: str | None = None
    series_index: float | None = None
    language: str | None = None
    publisher: str | None = None
    published_at: dt.datetime | None = None
    isbn13: str | None = None
    asin: str | None = None
    identifiers: dict[str, str] = field(default_factory=dict)
    custom_fields: dict[str, str] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    page_count: int | None = None
    duration_seconds: float | None = None
    cover_bytes: bytes | None = None
    cover_ext: str = ".jpg"
    # Audio: per-file durations (same order as the candidate's files) and a
    # chapter list of {"title", "start"} spanning all of them.
    file_durations: list[float] = field(default_factory=list)
    # Comics: the series name was guessed from the filename (no ComicInfo).
    series_from_filename: bool = False
    chapters: list[dict] = field(default_factory=list)


class ParseError(Exception):
    """The file exists but could not be understood. Non-fatal: the scanner logs
    it, records the file, and falls back to filename-derived metadata."""


class Parser(Protocol):
    extensions: tuple[str, ...]

    def parse(self, path: Path) -> ParsedMedia: ...


def sort_title_for(title: str) -> str:
    """Strip a leading article so "The Hobbit" files under H, as libraries expect."""
    lowered = title.lower()
    for article in ("the ", "a ", "an "):
        if lowered.startswith(article):
            return title[len(article) :].strip()
    return title.strip()
