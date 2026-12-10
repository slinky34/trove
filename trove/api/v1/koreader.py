"""KOReader plugin download and per-item highlights."""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_session_user, current_user
from trove.db import get_session
from trove.models import Bookmark, User

router = APIRouter(tags=["koreader"])
PLUGIN_DIR = Path(__file__).resolve().parents[2] / "koreader_plugin" / "trove.koplugin"


def _plugin_files() -> list[Path]:
    return [
        p for p in sorted(PLUGIN_DIR.rglob("*"))
        if p.is_file()
        and not any(part.startswith(".") or part == "__pycache__" for part in p.relative_to(PLUGIN_DIR).parts)
    ]


def plugin_version() -> str:
    m = re.search(r'version\s*=\s*"([^"]+)"', (PLUGIN_DIR / "_meta.lua").read_text())
    return m.group(1) if m else "0"


def _plugin_notes(version: str) -> str:
    """The plugin's own changelog section for `version`."""
    path = PLUGIN_DIR / "CHANGES.md"
    if not path.is_file():
        return ""
    text = path.read_text()
    m = re.search(rf"^## {re.escape(version)}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return (m.group(1) if m else "").strip()


def _zip(extra: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        files = _plugin_files()
        for path in files:
            zf.write(path, f"trove.koplugin/{path.relative_to(PLUGIN_DIR)}")
        # What this version is made of, so the plugin can drop files it no longer ships.
        zf.writestr("trove.koplugin/.files", "".join(f"{p.relative_to(PLUGIN_DIR)}\n" for p in files))
        for name, body in (extra or {}).items():
            zf.writestr(f"trove.koplugin/{name}", body)
    return buf.getvalue()


@router.get("/koreader/plugin.zip")
async def plugin_zip() -> Response:
    """The plugin folder, zipped. Unzip into KOReader's `plugins/` directory."""
    return Response(
        _zip(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="trove.koplugin.zip"'},
    )


@router.get("/koreader/plugin/latest")
async def plugin_latest() -> dict:
    """What the plugin's updater compares itself with: the version this server
    ships, its release notes, and every file with a checksum."""
    version = plugin_version()
    return {
        "version": version,
        "notes": _plugin_notes(version),
        "files": [
            {
                "path": str(p.relative_to(PLUGIN_DIR)),
                "size": p.stat().st_size,
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            }
            for p in _plugin_files()
        ],
    }


@router.get("/koreader/plugin/file")
async def plugin_file(path: str = Query(..., max_length=200)) -> FileResponse:
    """One plugin file, for the updater (no unzip needed on the e-reader)."""
    target = (PLUGIN_DIR / path).resolve()
    if PLUGIN_DIR.resolve() not in target.parents or target not in [p.resolve() for p in _plugin_files()]:
        raise HTTPException(404, "No such plugin file")
    return FileResponse(target, media_type="application/octet-stream")


class DeviceIn(BaseModel):
    name: str = Field(default="e-reader", min_length=1, max_length=60)


@router.post("/koreader/plugin/device")
async def plugin_for_device(
    body: DeviceIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_session_user),
) -> Response:
    """The plugin, already signed in: makes an API key for this device and
    puts it, with this server's address, in the zip. Nothing to type on the
    e-reader; the key shows up (and can be revoked) under API keys."""
    from trove import apikeys
    from trove.config import get_settings

    row, key = await apikeys.create(session, user, f"KOReader · {body.name.strip()}")
    await session.commit()
    server = get_settings().external_url.rstrip("/")
    if any(h in server for h in ("://localhost", "://127.0.0.1", "://0.0.0.0")) or "://" not in server:
        # TROVE_EXTERNAL_URL was left at its default: an e-reader can't reach
        # "localhost", so use the address this browser reached Trove on.
        server = str(request.base_url).rstrip("/")

    def lua(s: str) -> str:
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

    config = (
        "-- Written by Trove when you downloaded the plugin. Read once, then removed.\n"
        f"return {{ server = {lua(server)}, api_key = {lua(key)}, username = {lua(user.username)}, "
        f"device = {lua(body.name.strip())} }}\n"
    )
    return Response(
        _zip({"trove_config.lua": config}),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="trove.koplugin.zip"'},
    )


@router.get("/koreader/whoami")
async def whoami(user: User = Depends(current_user)) -> dict:
    """For the plugin to check its key, and learn the name to sync as."""
    return {"username": user.username, "display_name": user.display_name, "plugin_version": plugin_version()}


class HelloIn(BaseModel):
    device_id: str = Field(min_length=1, max_length=128)
    model: str | None = Field(default=None, max_length=128)
    version: str | None = Field(default=None, max_length=32)


@router.post("/koreader/hello")
async def hello(body: HelloIn, session: AsyncSession = Depends(get_session),
                user: User = Depends(current_user)) -> dict:
    """The plugin says which device and version it is, and gets this user's
    plugin settings (file naming, hiding audiobooks) back."""
    from trove import kodevices

    await kodevices.seen(session, user.id, body.device_id, model=body.model, plugin_version=body.version)
    await session.commit()
    return {"settings": kodevices.prefs(user), "plugin_version": plugin_version()}


@router.get("/koreader/overview")
async def overview(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    """BookOrbit-style status: sync login, devices, and what's been synced."""
    from sqlalchemy import func

    from trove import kodevices
    from trove.models import (
        Item,
        KoreaderAlias,
        KoreaderDevice,
        KosyncDocument,
        ListeningSession,
        MediaFile,
    )

    docs = (await session.execute(select(KosyncDocument).where(KosyncDocument.user_id == user.id))).scalars().all()
    hashes = [d.document for d in docs]
    matched = set()
    if hashes:
        matched = set((await session.execute(
            select(MediaFile.koreader_hash).where(MediaFile.koreader_hash.in_(hashes)))).scalars())
        matched |= set((await session.execute(
            select(KoreaderAlias.hash).where(KoreaderAlias.hash.in_(hashes)))).scalars())
    last = max((d.timestamp for d in docs), default=0)
    highlights = await session.scalar(select(func.count()).select_from(Bookmark).where(
        Bookmark.user_id == user.id, Bookmark.color.like("koreader%"), Bookmark.highlight_text.is_not(None))) or 0
    events = await session.scalar(select(func.count()).select_from(ListeningSession).where(
        ListeningSession.user_id == user.id, ListeningSession.device.like("KOReader%"))) or 0
    devices = (await session.execute(select(KoreaderDevice).where(KoreaderDevice.user_id == user.id)
                                     .order_by(KoreaderDevice.last_seen_at.desc().nulls_last()))).scalars().all()
    titles = {}
    ids = [d.last_item_id for d in devices if d.last_item_id]
    if ids:
        titles = dict((await session.execute(select(Item.id, Item.title).where(Item.id.in_(ids)))).all())
    per_device_docs: dict[str, int] = {}
    for d in docs:
        if d.device_id:
            per_device_docs[d.device_id] = per_device_docs.get(d.device_id, 0) + 1
    latest = plugin_version()
    return {
        "username": user.kosync_username or user.username,
        "login_set": bool(user.kosync_key_hash),
        "last_sync": last or None,
        "synced_books": len(docs),
        "matched_books": sum(1 for h in hashes if h in matched),
        "unmatched_books": sum(1 for h in hashes if h not in matched),
        "highlights": highlights,
        "reading_events": events,
        "latest_plugin": latest,
        "settings": kodevices.prefs(user),
        "devices": [{
            "id": d.id, "name": d.name or d.model or "KOReader", "model": d.model, "plugin_version": d.plugin_version,
            "up_to_date": bool(d.plugin_version) and d.plugin_version == latest,
            "last_seen_at": d.last_seen_at, "last_book": titles.get(d.last_item_id), "retired": d.retired,
            "synced_books": per_device_docs.get(d.device_id, 0),
        } for d in devices],
    }


class DeviceEdit(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    retired: bool | None = None


@router.patch("/koreader/devices/{device_id}")
async def edit_device(device_id: int, body: DeviceEdit, session: AsyncSession = Depends(get_session),
                      user: User = Depends(current_user)) -> dict:
    from trove.models import KoreaderDevice

    d = await session.get(KoreaderDevice, device_id)
    if d is None or d.user_id != user.id:
        raise HTTPException(404, "No such device")
    if body.name is not None:
        d.name = body.name.strip() or None
    if body.retired is not None:
        d.retired = body.retired
    await session.commit()
    return {"ok": True}


class PluginPrefsIn(BaseModel):
    hide_audiobooks: bool | None = None
    folder: str | None = None
    file: str | None = None
    # {library id: folder under the device's Trove folder}; "" goes back to the usual place.
    library_folders: dict[str, str] | None = Field(default=None, max_length=200)


@router.put("/koreader/settings")
async def save_plugin_settings(body: PluginPrefsIn, session: AsyncSession = Depends(get_session),
                               user: User = Depends(current_user)) -> dict:
    import json

    from trove import kodevices

    try:
        data = json.loads(user.preferences or "{}") or {}
    except ValueError:
        data = {}
    mine = kodevices.prefs(user)
    stored = data.get("koreader") if isinstance(data.get("koreader"), dict) else {}
    saved = {k: v for k, v in stored.items() if k in kodevices.DEFAULT_PREFS}
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "library_folders":  # merge: one library at a time, "" clears it
            merged = dict(mine.get("library_folders") or {})
            for lib_id, folder in v.items():
                if kodevices.clean_folder(folder):
                    merged[str(lib_id)] = folder
                else:
                    merged.pop(str(lib_id), None)
            v = kodevices.clean_library_folders(merged)
        mine[k] = v
        saved[k] = v
    # Keep only what was chosen, so a later change to a default reaches everyone who never picked.
    data["koreader"] = saved
    u = await session.get(User, user.id)
    u.preferences = json.dumps(data)
    await session.commit()
    return kodevices.prefs(u)


from trove.highlights import color_of, source_of  # noqa: E402


@router.get("/items/{item_id}/highlights")
async def highlights(
    item_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> list[dict]:
    rows = await session.execute(
        select(Bookmark)
        .where(Bookmark.user_id == user.id, Bookmark.item_id == item_id)
        .order_by(Bookmark.created_at)
    )
    return [
        {
            "id": b.id,
            "text": b.highlight_text,
            "note": b.note,
            "chapter": b.title,
            "locator": b.locator,
            "source": source_of(b),
            "color": color_of(b),
            "percent": b.percent,
            "created_at": b.created_at,
        }
        for b in rows.scalars()
    ]


# -- Linking books already on the e-reader ------------------------------------
# A book copied onto the Kobo some other way (sideloaded, a different edition,
# one Calibre rewrote) has a KOReader hash Trove doesn't know, so its progress,
# status and highlights don't land anywhere. The plugin asks Trove which of its
# files it knows, gets best guesses for the rest, and links the ones the reader
# confirms (a KoreaderAlias, as for the screen-sized comic copies).

_CHAPTER_RE = re.compile(r"(?:\bch(?:apter|ap)?\.?\s*|\bep(?:isode)?\.?\s*|\bvol(?:ume)?\.?\s*|#)(\d+(?:\.\d+)?)", re.I)
_HASH_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")


def _norm(text: str) -> str:
    text = text.lower().replace("’", "'").replace("‘", "'").replace("_", " ")
    text = re.sub(r"[\[\(\{].*?[\]\)\}]", " ", text)
    text = re.sub(r"[^\w' ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_name(text: str) -> tuple[str, float | None]:
    """'Who's Your Daddy - Ch.47 THE END [Official]' -> ("who's your daddy", 47.0).
    A plain book title comes back with no number."""
    text = re.sub(r"\.(epub|kepub|pdf|cbz|cbr|zip|mobi|azw3?|fb2|txt)$", "", text.strip(), flags=re.I)
    text = text.replace("_", " ")
    number = None
    m = _CHAPTER_RE.search(text)
    if m:
        number = float(m.group(1))
        text = text[: m.start()]
    elif " - " in text:
        head, _, tail = text.partition(" - ")
        lead = re.match(r"\s*(\d+(?:\.\d+)?)\b", tail)
        if lead:
            number, text = float(lead.group(1)), head
    base = _norm(text.split(" - ")[0] if number is not None else text)
    return base.strip(" -"), number


class MatchFile(BaseModel):
    hash: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=512)
    authors: str | None = Field(default=None, max_length=512)
    name: str | None = Field(default=None, max_length=1024)


class MatchIn(BaseModel):
    files: list[MatchFile] = Field(max_length=200)
    guesses: int = Field(default=4, ge=0, le=10)


async def _guess(session: AsyncSession, user: User, f: MatchFile, limit: int) -> list[tuple[float, object]]:
    """Library items this file is probably a copy of, best first, with a 0–1 score."""
    from difflib import SequenceMatcher

    from trove.api.access import library_condition
    from trove.models import Author, Item, ItemCredit, Series

    scored: dict[int, tuple[float, object]] = {}
    allowed = library_condition(user)
    tries = [parse_name(t) for t in (f.title, f.name) if t]
    for base, number in tries:
        if not base:
            continue
        # Search on the longest plain word: quotes and apostrophes differ between copies.
        words = sorted((w for w in re.split(r"[^\w]+", base) if len(w) >= 3), key=len, reverse=True)
        key = words[0] if words else base
        if number is not None:
            series = (await session.execute(
                select(Series).where(Series.name.ilike(f"%{key}%")).limit(60))).scalars().all()
            for s in series:
                ratio = SequenceMatcher(None, base, _norm(s.name)).ratio()
                if ratio < 0.6:
                    continue
                stmt = select(Item).where(Item.series_id == s.id, Item.series_index == number)
                if allowed is not None:
                    stmt = stmt.where(allowed)
                for it in (await session.execute(stmt.limit(3))).scalars():
                    score = 0.5 + 0.5 * ratio
                    if it.id not in scored or scored[it.id][0] < score:
                        scored[it.id] = (score, it)
        stmt = select(Item).where(Item.title.ilike(f"%{key}%"))
        if allowed is not None:
            stmt = stmt.where(allowed)
        for it in (await session.execute(stmt.limit(80))).scalars():
            ratio = SequenceMatcher(None, base, _norm(it.title)).ratio()
            if number is not None and it.series_index is not None and it.series_index != number:
                ratio -= 0.3
            if ratio < 0.6:
                continue
            score = 0.85 * ratio
            if f.authors:
                names = (await session.execute(
                    select(Author.name).join(ItemCredit).where(ItemCredit.item_id == it.id))).scalars().all()
                if any(_norm(a) in _norm(f.authors) or _norm(f.authors) in _norm(a) for a in names):
                    score += 0.15
            if it.id not in scored or scored[it.id][0] < score:
                scored[it.id] = (score, it)
    return sorted(scored.values(), key=lambda p: -p[0])[:limit]


@router.post("/koreader/match")
async def match_files(body: MatchIn, session: AsyncSession = Depends(get_session),
                      user: User = Depends(current_user)) -> dict:
    """For each file on the e-reader: the Trove item it already syncs with
    (by its KOReader hash), or the likeliest items it could be linked to."""
    from trove.api.access import check_item_async
    from trove.api.v1.items import _DETAIL_LOADERS, _progress_map, _to_out
    from trove.kosync.router import item_for_hash
    from trove.models import Item, MediaFile

    results = []
    for f in body.files:
        entry: dict = {"hash": f.hash, "item": None, "linked": None, "guesses": []}
        item_id = await item_for_hash(session, f.hash[:64]) if _HASH_RE.match(f.hash) else None
        if item_id is not None:
            item = await session.get(Item, item_id, options=list(_DETAIL_LOADERS))
            try:
                await check_item_async(session, user, item)
            except HTTPException:
                item = None
            if item is not None:
                progress = await _progress_map(session, user.id, [item.id])
                entry["item"] = _to_out(item, progress.get(item.id)).model_dump(mode="json")
                own = await session.scalar(select(MediaFile.id).where(MediaFile.koreader_hash == f.hash).limit(1))
                entry["linked"] = "file" if own else "link"
        if entry["item"] is None and body.guesses:
            found = await _guess(session, user, f, body.guesses)
            if found:
                ids = [it.id for _s, it in found]
                rows = {i.id: i for i in (await session.execute(
                    select(Item).options(*_DETAIL_LOADERS).where(Item.id.in_(ids)))).scalars()}
                progress = await _progress_map(session, user.id, ids)
                entry["guesses"] = [
                    {"score": round(score, 3), "item": _to_out(rows[it.id], progress.get(it.id)).model_dump(mode="json")}
                    for score, it in found if it.id in rows
                ]
        results.append(entry)
    return {"results": results}


def _may_change(alias, user: User) -> None:
    """A link belongs to whoever made it. Trove's own e-reader copies, and links
    another account made, only an admin can repoint or remove."""
    if user.is_admin or (alias.user_id is not None and alias.user_id == user.id):
        return
    raise HTTPException(403, "Another account linked this file. Ask an admin to change it.")


class LinkIn(BaseModel):
    hash: str = Field(min_length=1, max_length=64)
    item_id: int


@router.post("/koreader/link")
async def link_file(body: LinkIn, session: AsyncSession = Depends(get_session),
                    user: User = Depends(current_user)) -> dict:
    """Link a file on the e-reader (by its KOReader hash) to a Trove item, so
    its progress, status and highlights land on that item from now on. What
    KOReader already sent for it is copied over straight away."""
    from trove.api.access import check_item_async
    from trove.api.v1.items import _DETAIL_LOADERS, _progress_map, _to_out
    from trove.kosync.router import _mirror
    from trove.models import Item, KoreaderAlias, KosyncDocument, MediaFile

    if not _HASH_RE.match(body.hash):
        raise HTTPException(400, "Not a KOReader document hash")
    item = await session.get(Item, body.item_id, options=list(_DETAIL_LOADERS))
    await check_item_async(session, user, item)
    if await session.scalar(select(MediaFile.id).where(MediaFile.koreader_hash == body.hash).limit(1)):
        raise HTTPException(409, "That file is already one of Trove's own files")
    alias = await session.get(KoreaderAlias, body.hash)
    if alias is None:
        session.add(KoreaderAlias(hash=body.hash, item_id=item.id, user_id=user.id))
    elif alias.item_id != item.id:
        _may_change(alias, user)
        alias.item_id = item.id
        alias.user_id = user.id
    await session.flush()
    doc = await session.scalar(select(KosyncDocument).where(
        KosyncDocument.user_id == user.id, KosyncDocument.document == body.hash))
    if doc is not None and doc.percentage:
        await _mirror(session, user.id, body.hash, doc.percentage, doc.device)
    await session.commit()
    progress = await _progress_map(session, user.id, [item.id])
    return {"item": _to_out(item, progress.get(item.id)).model_dump(mode="json")}


@router.delete("/koreader/link/{doc_hash}")
async def unlink_file(doc_hash: str, session: AsyncSession = Depends(get_session),
                      user: User = Depends(current_user)) -> dict:
    """Undo a link made with POST /koreader/link."""
    from trove.api.access import check_item_async
    from trove.models import Item, KoreaderAlias

    alias = await session.get(KoreaderAlias, doc_hash[:64])
    if alias is None:
        return {"ok": True}
    await check_item_async(session, user, await session.get(Item, alias.item_id))
    _may_change(alias, user)
    await session.delete(alias)
    await session.commit()
    return {"ok": True}


# -- Send to Kobo -------------------------------------------------------------
# Books picked on the web ("Send to Kobo") wait in the user's queue until the
# plugin next syncs, downloads them and says they're done.

QUEUE_MAX = 500


class QueueIn(BaseModel):
    item_ids: list[int] = Field(default_factory=list, max_length=QUEUE_MAX)


def _queue_of(user: User) -> tuple[dict, list[int]]:
    import json

    try:
        data = json.loads(user.preferences or "{}") or {}
    except ValueError:
        data = {}
    raw = data.get("kobo_queue")
    queue = [int(i) for i in raw if isinstance(i, int)] if isinstance(raw, list) else []
    return data, queue


async def _save_queue(session: AsyncSession, user: User, data: dict, queue: list[int]) -> list[int]:
    import json

    data["kobo_queue"] = queue[-QUEUE_MAX:]
    u = await session.get(User, user.id)
    u.preferences = json.dumps(data)
    await session.commit()
    return data["kobo_queue"]


@router.get("/koreader/queue")
async def get_queue(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    u = await session.get(User, user.id)
    return {"item_ids": _queue_of(u)[1]}


@router.post("/koreader/queue")
async def add_to_queue(body: QueueIn, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)) -> dict:
    from trove.api.access import library_condition
    from trove.models import Item

    stmt = select(Item.id).where(Item.id.in_(body.item_ids or [-1]))
    if (cond := library_condition(user)) is not None:
        stmt = stmt.where(cond)
    allowed = set((await session.execute(stmt)).scalars())
    u = await session.get(User, user.id)
    data, queue = _queue_of(u)
    added = list(dict.fromkeys(i for i in body.item_ids if i in allowed and i not in queue))
    queue = await _save_queue(session, u, data, queue + added)
    return {"added": len(added), "item_ids": queue}


@router.post("/koreader/queue/done")
async def queue_done(body: QueueIn, session: AsyncSession = Depends(get_session),
                     user: User = Depends(current_user)) -> dict:
    u = await session.get(User, user.id)
    data, queue = _queue_of(u)
    done = set(body.item_ids)
    queue = await _save_queue(session, u, data, [i for i in queue if i not in done])
    return {"item_ids": queue}


# ---- Series kept up to date: one small answer for all of them ----------------------------

class _FollowedIn(BaseModel):
    id: int
    # True for a series downloaded whole (read chapters too); False sends only unread ones.
    all: bool = False


class _FollowedBody(BaseModel):
    series: list[_FollowedIn] = Field(default_factory=list, max_length=500)


_ENTRY_KEYS = ("id", "library_id", "media_type", "title", "series_id", "series_name", "series_index",
               "authors", "page_count", "formats", "kind", "volume", "number", "side", "streamed",
               "official_title", "year")


def _slim(entry: dict) -> dict:
    out = {k: entry.get(k) for k in _ENTRY_KEYS}
    out["authors"] = (out.get("authors") or [])[:3]
    pr = entry.get("progress")
    out["progress"] = {"status": pr["status"]} if pr and pr.get("status") else None
    return out


@router.post("/koreader/followed")
async def followed_series(body: _FollowedBody, session: AsyncSession = Depends(get_session),
                          user: User = Depends(current_user)) -> dict:
    """What the Kobo needs to top up every series it keeps up to date, in one
    request: each series' entries in reading order with only the fields the
    plugin uses, and finished ones left out unless the whole series is kept.
    Replaces one full series page per series (slow to fetch and to read on a
    Kobo)."""
    from trove.api.v1.series import series_detail

    out: dict[str, dict] = {}
    for f in body.series:
        try:
            d = await series_detail(f.id, session, user)
        except HTTPException:
            continue
        slim = {"id": d["id"], "name": d["name"], "media_type": d["media_type"],
                "continue_item_id": d["continue_item_id"]}
        for kind in ("volumes", "chapters", "specials"):
            slim[kind] = [_slim(e) for e in d[kind]
                          if f.all or not (e.get("progress") and e["progress"].get("status") == "finished")]
        out[str(f.id)] = slim
    return {"series": out}
