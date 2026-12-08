"""Comic reading lists (.cbl, the ComicRack format Kavita and Komga import):
an ordered list of series + issue numbers, matched against this library and
saved as an ordered shelf. Issues the library doesn't have are reported back."""

from __future__ import annotations

import re
import uuid as uuidlib
from dataclasses import dataclass

from defusedxml import ElementTree as ET
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import Collection, CollectionEntry, Item, MediaType, Series


class ReadingListError(Exception):
    pass


@dataclass
class Entry:
    series: str
    number: str
    volume: str | None
    year: str | None


def parse_cbl(data: bytes) -> tuple[str, list[Entry]]:
    if b"<!DOCTYPE" in data[:2000] or b"<!ENTITY" in data[:4000]:
        raise ReadingListError("That file has a DTD; plain .cbl files don't")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise ReadingListError(f"Not a readable .cbl file ({e})") from e
    name = (root.findtext("Name") or "Reading list").strip()[:255]
    entries = []
    for book in root.iter("Book"):
        series = (book.get("Series") or "").strip()
        if not series:
            continue
        entries.append(Entry(series, (book.get("Number") or "").strip(), book.get("Volume"), book.get("Year")))
    if not entries:
        raise ReadingListError("That reading list has no books in it")
    return name, entries


def norm(name: str) -> str:
    name = re.sub(r"\(\d{4}\)", "", name.lower())
    name = re.sub(r"^the\s+", "", name)
    return re.sub(r"[^a-z0-9]+", "", name)


def _num(value: str) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", value or "")
    return float(m.group()) if m else None


async def import_cbl(session: AsyncSession, user_id: int, data: bytes, library_ids: list[int] | None = None) -> dict:
    name, entries = parse_cbl(data)
    stmt = select(Series)
    if library_ids is not None:
        stmt = stmt.where(Series.library_id.in_(library_ids))
    by_name: dict[str, list[Series]] = {}
    for s in (await session.execute(stmt)).scalars():
        by_name.setdefault(norm(s.name), []).append(s)

    found: list[int] = []
    missing: list[dict] = []
    issue_cache: dict[int, dict[float, int]] = {}
    for e in entries:
        candidates = by_name.get(norm(e.series), [])
        if len(candidates) > 1 and e.volume:  # "Batman (2011)": prefer the one whose name has the year
            dated = [s for s in candidates if e.volume in s.name]
            candidates = dated or candidates
        number = _num(e.number)
        hit = None
        for s in candidates:
            if s.id not in issue_cache:
                rows = await session.execute(
                    select(Item.id, Item.series_index).where(Item.series_id == s.id, Item.media_type == MediaType.COMIC))
                issue_cache[s.id] = {idx: iid for iid, idx in rows.all() if idx is not None}
            if number is not None and number in issue_cache[s.id]:
                hit = issue_cache[s.id][number]
                break
        if hit is None:
            missing.append({"series": e.series, "number": e.number, "year": e.year})
        elif hit not in found:
            found.append(hit)

    shelf = Collection(user_id=user_id, name=name, uuid=str(uuidlib.uuid4()), icon="list",
                       description=f"Reading list ({len(entries)} issues, imported from .cbl)", pinned=True)
    session.add(shelf)
    await session.flush()
    for pos, iid in enumerate(found, start=1):
        session.add(CollectionEntry(collection_id=shelf.id, item_id=iid, position=pos))
    await session.commit()
    return {"shelf_id": shelf.id, "name": name, "total": len(entries), "matched": len(found), "missing": missing[:500]}
