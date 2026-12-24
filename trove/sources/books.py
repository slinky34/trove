"""Built-in book and audiobook fetching (the Shelfmark replacement).

Two routes:

* Direct download (ebooks): Anna's Archive / Library Genesis, by MD5. The file
  is streamed straight into the ebook library as `<Author>/<Title>.<ext>`.
* Indexers (audiobooks, and ebooks the direct sources lack): Prowlarr search,
  then qBittorrent or SABnzbd downloads it. A poller watches the client and,
  when done, copies the files into the right library (copy, not move, so
  torrents keep seeding).

Either way the destination library is rescanned and the request becomes
"available" once the scanner has the item.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove import activity
from trove.models import Library, MediaRequest
from trove.sources import audiobookbay, direct, gutenberg

log = logging.getLogger(__name__)
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
TIMEOUT = httpx.Timeout(30.0, read=120.0)

EBOOK_EXTS = {".epub", ".azw3", ".mobi", ".pdf", ".fb2", ".kepub", ".azw", ".djvu", ".cbz"}
AUDIO_EXTS = {".m4b", ".mp3", ".m4a", ".flac", ".ogg", ".opus", ".aac"}
# Newznab/Torznab categories.
CAT_EBOOK = [7000, 7020]
CAT_AUDIOBOOK = [3030]


class BookSourceError(Exception):
    pass


# Requests Trove is busy with right now, by id, so one can be stopped halfway.
# "cancelled": asked to stop. "saved": the files are in the library, too late to stop.
# "client": the download client that took it, and its name for it there.
_busy: dict[int, dict[str, Any]] = {}


@contextmanager
def busy(request_id: int, **state: Any) -> Iterator[dict[str, Any]]:
    entry = _busy[request_id] = dict(state)
    try:
        yield entry
    finally:
        if _busy.get(request_id) is entry:
            del _busy[request_id]


def is_busy(request_id: int) -> bool:
    return request_id in _busy


def stop(request_id: int) -> str | None:
    """Stop fetching a request: "stopping", "saved" when it's too late, None if nothing runs."""
    entry = _busy.get(request_id)
    if entry is None:
        return None
    if entry.get("saved"):
        return "saved"
    entry["cancelled"] = True
    return "stopping"


def safe_name(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name or "").strip(" .")
    return re.sub(r"\s+", " ", cleaned)[:150] or "Unknown"


# A request that only Project Gutenberg could be asked about, and it had nothing.
NOT_FREE = ("Approved. Project Gutenberg doesn't have it; it will be fetched automatically once "
            "another download source is set up (Settings → Sources).")

SOURCE_IDS = ["annas_fast", "libgen", "prowlarr", "audiobookbay", "gutenberg"]


def source_order(cfg: dict[str, Any]) -> list[str]:
    """Every source id in the operator's priority order (unknown ids dropped,
    missing ones appended)."""
    listed = [x.strip() for x in str(cfg.get("source_order") or "").split(",") if x.strip() in SOURCE_IDS]
    return list(dict.fromkeys(listed + SOURCE_IDS))


def source_on(cfg: dict[str, Any], sid: str) -> bool:
    return sid not in {x.strip() for x in str(cfg.get("source_disabled") or "").split(",")}


def enabled_sources(cfg: dict[str, Any], kind: str | None = None) -> list[str]:
    """Search sources usable for this kind, in priority order."""
    ready = {
        "libgen": kind != "audiobook" and bool((cfg.get("libgen_mirrors") or "").strip()),
        "prowlarr": bool(cfg.get("prowlarr_url") and cfg.get("prowlarr_api_key")),
        "audiobookbay": kind in (None, "audiobook") and bool((cfg.get("abb_hostname") or "").strip())
        and bool(cfg.get("qbittorrent_url")),
        "gutenberg": kind != "audiobook",
    }
    return [sid for sid in source_order(cfg) if ready.get(sid) and source_on(cfg, sid)]


# "[EN]", "[BD FR]", "(German)", "- ITA -" style hints in release names.
_LANG_TAGS = {
    "en": ("en", "eng", "english"), "de": ("de", "ger", "deu", "german", "deutsch"),
    "fr": ("fr", "fre", "fra", "french", "francais"), "es": ("es", "spa", "spanish", "espanol"),
    "it": ("it", "ita", "italian", "italiano"), "pt": ("pt", "por", "portuguese"),
    "nl": ("nl", "dut", "nld", "dutch"), "ru": ("ru", "rus", "russian"), "pl": ("pl", "pol", "polish"),
    "ja": ("ja", "jpn", "japanese"), "zh": ("zh", "chi", "zho", "chinese"), "sv": ("sv", "swe", "swedish"),
}


def language_from_name(name: str) -> str | None:
    """ISO code from bracketed tags in a release/file path, or None."""
    for group in re.findall(r"[\[(]([^\])]{1,30})[\])]", name or ""):
        words = {w.lower() for w in re.split(r"[\s,/_.-]+", group) if w}
        for code, names in _LANG_TAGS.items():
            if words & set(names):
                return code
    return None


def _formats(cfg: dict[str, Any]) -> list[str]:
    return [
        f.strip().lower().lstrip(".")
        for f in (cfg.get("book_formats") or "epub").split(",")
        if f.strip()
    ]


def _languages(cfg: dict[str, Any]) -> list[str]:
    return [x.strip().lower() for x in (cfg.get("book_languages") or "").split(",") if x.strip()]


# -- search -----------------------------------------------------------------------


async def search(cfg: dict[str, Any], kind: str, q: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Results from every enabled source, plus per-source error messages."""
    tasks: dict[str, Any] = {}
    for source in enabled_sources(cfg, kind):
        if source == "libgen":
            tasks[source] = direct.libgen_search(cfg, q, _formats(cfg), _languages(cfg))
        elif source == "prowlarr":
            tasks[source] = prowlarr_search(cfg, q, kind)
        elif source == "audiobookbay":
            tasks[source] = abb_search(cfg, q)
        elif source == "gutenberg":
            tasks[source] = gutenberg.search(q, _languages(cfg))
    results: list[dict[str, Any]] = []
    errors: list[str] = []
    if not tasks:
        # No download source yet: search the Open Library catalogue so a request
        # can still be made. It is fetched once a source is configured.
        try:
            return await openlibrary_search(q, kind), []
        except httpx.HTTPError as exc:
            return [], [f"Open Library: {exc}"]
    if list(tasks) == ["gutenberg"]:
        # It has only old books. Newer ones can still be requested from the catalogue.
        tasks["openlibrary"] = openlibrary_search(q, kind)
    outcomes = await asyncio.gather(*tasks.values(), return_exceptions=True)
    for source, outcome in zip(tasks, outcomes, strict=True):
        if isinstance(outcome, Exception):
            errors.append(f"{source}: {outcome}")
            continue
        results.extend(outcome)
    if cfg.get("detect_language_from_path"):
        results = _filter_language(results, cfg)
    return _rank(results, cfg), errors


def _filter_language(results: list[dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Drop results whose name carries a language tag that isn't wanted.
    Results with no language and no tag are kept (benefit of the doubt)."""
    wanted = set(_languages(cfg))
    if not wanted:
        return results
    out = []
    for r in results:
        lang = (r["payload"].get("language") or "").lower()
        code = next((c for c, names in _LANG_TAGS.items() if lang and (lang == c or lang in names)), None)
        if code is None:
            code = language_from_name(r.get("title") or "") or language_from_name(r["payload"].get("path") or "")
            if code:
                r["payload"]["language"] = code
        if code is None or code in wanted:
            out.append(r)
    return out


async def abb_search(cfg: dict[str, Any], q: str) -> list[dict[str, Any]]:
    try:
        rows = await audiobookbay.search(cfg, q)
    except audiobookbay.AbbError as exc:
        raise BookSourceError(str(exc)) from exc
    return [
        {
            "id": f"abb:{row['detail_url']}",
            "title": row["title"],
            "creator": "",
            "year": None,
            "cover": row["cover"],
            "subtitle": " · ".join(x for x in (
                "AudiobookBay", row["format"].upper(), row["bitrate"], row["size"], row["language"], row["posted"]) if x),
            "payload": {
                "source": "audiobookbay",
                "protocol": "torrent",
                "detail_url": row["detail_url"],
                "format": row["format"],
                "language": row["language"],
                "title": row["title"],
            },
        }
        for row in rows
    ]


async def openlibrary_search(q: str, kind: str = "book", limit: int = 24) -> list[dict[str, Any]]:
    """Catalogue-only results (no files): used to make requests before any
    download source is set up."""
    async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": "Trove/0.2"}) as client:
        r = await client.get(
            "https://openlibrary.org/search.json",
            params={"q": q[:200], "limit": limit,
                    "fields": "key,title,author_name,first_publish_year,cover_i"},
        )
        r.raise_for_status()
        docs = r.json().get("docs", [])
    return [
        {
            "id": f"openlibrary:{d.get('key')}",
            "title": d.get("title", ""),
            "creator": ", ".join((d.get("author_name") or [])[:3]),
            "year": str(d.get("first_publish_year") or "") or None,
            "cover": f"https://covers.openlibrary.org/b/id/{d['cover_i']}-M.jpg" if d.get("cover_i") else None,
            "subtitle": "Open Library catalogue",
            "payload": {"source": "openlibrary"},
        }
        for d in docs
    ]


def _rank(results: list[dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    formats = _formats(cfg)

    order = source_order(cfg)

    def key(r: dict[str, Any]) -> tuple:
        fmt = (r["payload"].get("format") or "").lower()
        src = r["payload"].get("source") or ""
        return (
            order.index(src) if src in order else len(order),
            formats.index(fmt) if fmt in formats else len(formats),
            -(r["payload"].get("seeders") or 0),
        )

    return sorted(results, key=key)


def _human(size: int | None) -> str:
    if not size:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


async def prowlarr_search(cfg: dict[str, Any], q: str, kind: str) -> list[dict[str, Any]]:
    cats = CAT_AUDIOBOOK if kind == "audiobook" else CAT_EBOOK
    params = [("query", q), ("type", "search"), ("limit", "100")] + [
        ("categories", str(c)) for c in cats
    ]
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        try:
            r = await client.get(
                cfg["prowlarr_url"].rstrip("/") + "/api/v1/search",
                params=params,
                headers={"X-Api-Key": cfg["prowlarr_api_key"]},
            )
        except httpx.HTTPError as exc:
            raise BookSourceError(f"Couldn't reach Prowlarr: {exc}") from exc
    if r.status_code == 401:
        raise BookSourceError("Prowlarr didn't accept the API key")
    if r.status_code >= 400:
        raise BookSourceError(f"Prowlarr said {r.status_code}")
    out = []
    for rel in r.json():
        protocol = rel.get("protocol")
        if protocol == "torrent" and not cfg.get("qbittorrent_url"):
            continue
        if protocol == "usenet" and not cfg.get("sabnzbd_url"):
            continue
        title = rel.get("title") or ""
        fmt = next(
            (e for e in ("m4b", "mp3", "epub", "azw3", "mobi", "pdf") if e in title.lower()), ""
        )
        out.append(
            {
                "id": f"prowlarr:{rel.get('indexerId')}:{rel.get('guid')}",
                "title": title,
                "creator": "",
                "year": None,
                "cover": None,
                "subtitle": " · ".join(
                    x
                    for x in (
                        rel.get("indexer"),
                        protocol,
                        _human(rel.get("size")),
                        f"{rel.get('seeders')} seeders" if rel.get("seeders") is not None else None,
                    )
                    if x
                ),
                "payload": {
                    "source": "prowlarr",
                    "protocol": protocol,
                    "format": fmt,
                    "download_url": rel.get("downloadUrl"),
                    "magnet": rel.get("magnetUrl"),
                    "guid": rel.get("guid"),
                    "indexer_id": rel.get("indexerId"),
                    "seeders": rel.get("seeders") or 0,
                    "size": rel.get("size"),
                },
            }
        )
    return out


async def test(cfg: dict[str, Any], name: str) -> str:
    if name == "mangadex":
        from trove.sources import mangadex

        hits = await mangadex.search("one piece", limit=1)
        return "MangaDex reachable" if hits else "MangaDex reachable (no results)"
    if name == "direct":
        if "libgen" not in enabled_sources(cfg, "book"):
            raise BookSourceError("Add a Libgen mirror first")
        try:
            found = await direct.libgen_search(cfg, "dune", [], [])
        except direct.DirectError as exc:
            raise BookSourceError(str(exc)) from exc
        note = f"Libgen: {len(found)} results for a test search"
        if cfg.get("annas_key") and cfg.get("annas_base_url"):
            note += "; Anna's Archive key set (checked when downloading)"
        return note
    if name == "audiobookbay":
        try:
            found = await audiobookbay.search({**cfg, "abb_max_pages": 1}, "dune")
        except audiobookbay.AbbError as exc:
            raise BookSourceError(str(exc)) from exc
        note = f"AudiobookBay: {len(found)} results for a test search"
        if not cfg.get("qbittorrent_url"):
            note += " (add qBittorrent below to download them)"
        return note
    if name == "prowlarr":
        if not cfg.get("prowlarr_url"):
            raise BookSourceError("Prowlarr isn't set up")
        await prowlarr_search(cfg, "test", "book")
        parts = ["Prowlarr OK"]
        if cfg.get("qbittorrent_url"):
            async with _Qbit(cfg) as qb:
                await qb.login()
            parts.append("qBittorrent OK")
        if cfg.get("sabnzbd_url"):
            await _sab(cfg, {"mode": "version"})
            parts.append("SABnzbd OK")
        return ", ".join(parts)
    raise BookSourceError(f"Unknown source {name}")


# -- fetch ------------------------------------------------------------------------


async def _destination(session: AsyncSession, cfg: dict[str, Any], kind: str) -> Library:
    key = "audiobook_library_id" if kind == "audiobook" else "book_library_id"
    library = await session.get(Library, cfg.get(key) or 0)
    folder = cfg.get("audiobook_folder" if kind == "audiobook" else "book_folder")
    if library is None and folder:
        # Asked for as a plain folder: saved there, never scanned. Not added to the database.
        return Library(name=folder, path=folder)
    if library is None:
        from trove.services.errors import ServiceNotConnected

        raise ServiceNotConnected(
            f"Approved. Pick an {'audiobook' if kind == 'audiobook' else 'ebook'} download library in Settings → Sources."
        )
    return library


async def fetch(
    session: AsyncSession, cfg: dict[str, Any], req: MediaRequest, payload: dict[str, Any],
    entry: dict[str, Any] | None = None,
) -> None:
    """Raises activity.Cancelled when `entry` (see `busy`) was asked to stop."""
    library = await _destination(session, cfg, req.kind)
    activity.check(entry)
    source = payload.get("source")
    if source == "libgen":
        req.status, req.service, req.note = "processing", source, "Downloading…"
        await session.commit()
        try:
            target = await direct.download(cfg, payload, Path(library.path), req.creator, req.title, entry)
        except direct.DirectError as exc:
            raise BookSourceError(str(exc)) from exc
        req.note = f"Saved {target.name}"
        await session.commit()
        await _rescan(library.id)
        return
    if source == "gutenberg":
        req.status, req.service, req.note = "processing", source, "Downloading…"
        await session.commit()
        try:
            target = await gutenberg.download(payload, Path(library.path), req.creator, req.title, entry)
        except gutenberg.GutenbergError as exc:
            raise BookSourceError(str(exc)) from exc
        req.note = f"Saved {target.name}"
        await session.commit()
        await _rescan(library.id)
        return
    if source == "audiobookbay":
        if not cfg.get("qbittorrent_url"):
            raise BookSourceError("AudiobookBay releases need qBittorrent (Settings → Sources)")
        try:
            magnet = await audiobookbay.magnet_for(cfg, payload.get("detail_url") or "", payload.get("title") or req.title)
        except audiobookbay.AbbError as exc:
            raise BookSourceError(str(exc)) from exc
        activity.check(entry)
        async with _Qbit(cfg) as qb:
            await qb.add({"magnet": magnet}, tag=f"trove-{req.id}")
        req.service, req.external_ref = "qbittorrent", f"trove-{req.id}"
        req.status, req.note = "processing", "Sent to qbittorrent (AudiobookBay)"
        if entry is not None:
            entry["client"] = (req.service, req.external_ref)
        return
    if source == "prowlarr":
        _check_prowlarr_payload(cfg, payload)
        protocol = payload.get("protocol")
        if protocol == "torrent":
            async with _Qbit(cfg) as qb:
                await qb.add(payload, tag=f"trove-{req.id}")
            req.service, req.external_ref = "qbittorrent", f"trove-{req.id}"
        elif protocol == "usenet":
            nzo = await _sab_add(cfg, payload, req.id)
            req.service, req.external_ref = "sabnzbd", nzo
        else:
            raise BookSourceError(f"Unknown download protocol {protocol!r}")
        req.status, req.note = "processing", f"Sent to {req.service}"
        if entry is not None:
            entry["client"] = (req.service, req.external_ref)
        return
    # A request without a picked file (typed in, or picked from the Open Library
    # catalogue): search the download sources and take the best match.
    from trove.services.errors import ServiceNotConnected

    usable = enabled_sources(cfg, req.kind)
    if not usable:
        raise ServiceNotConnected(
            "Approved. Waiting for a download source (Settings → Sources); "
            "it will be fetched automatically once one is set up."
        )
    query = f"{req.title} {req.creator or ''}".strip()
    results, errors = await search(cfg, req.kind, query)
    results = [r for r in results if r["payload"].get("source") != "openlibrary"]
    results = [r for r in results if r["payload"].get("source") != "gutenberg" or gutenberg.is_book(r, req.title, req.creator)]
    if not results and usable == ["gutenberg"] and not errors:
        raise ServiceNotConnected(NOT_FREE)
    if not results:
        raise BookSourceError("No download found. " + "; ".join(errors))
    await fetch(session, cfg, req, results[0]["payload"], entry)


def _check_prowlarr_payload(cfg: dict[str, Any], payload: dict[str, Any]) -> None:
    """A request's payload comes from the browser. Only accept release links
    that point at the configured Prowlarr (its download proxy) or real magnet
    links, so a request can't make Trove or the download client fetch an
    arbitrary (e.g. internal) URL."""
    base = (cfg.get("prowlarr_url") or "").rstrip("/")
    url = str(payload.get("download_url") or "")
    magnet = str(payload.get("magnet") or "")
    if magnet and not magnet.startswith("magnet:?"):
        raise BookSourceError("Invalid magnet link")
    if url and not (base and (url == base or url.startswith(base + "/"))):
        raise BookSourceError("Release link doesn't come from your Prowlarr; search again")
    if not url and not magnet:
        raise BookSourceError("This release has no download link")


async def _rescan(library_id: int | None) -> None:
    if library_id is None:
        return
    from trove.api.v1.libraries import run_scan

    asyncio.get_running_loop().create_task(run_scan(library_id))


# -- qBittorrent --------------------------------------------------------------------


class _Qbit:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        self.base = cfg["qbittorrent_url"].rstrip("/")
        # qBittorrent's CSRF check wants a matching Referer/Origin.
        headers = {"Referer": self.base, "Origin": self.base}
        self.key = (cfg.get("qbittorrent_api_key") or "").strip()
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        self.client = httpx.AsyncClient(timeout=TIMEOUT, headers=headers)

    async def __aenter__(self) -> _Qbit:
        return self

    async def __aexit__(self, *exc) -> None:
        await self.client.aclose()

    async def login(self) -> None:
        if self.key:
            # A key goes along with every call, and signing in with one is refused.
            try:
                r = await self.client.get(f"{self.base}/api/v2/app/version")
            except httpx.HTTPError as exc:
                raise BookSourceError(f"Couldn't reach qBittorrent: {exc}") from exc
            if r.status_code >= 400:
                raise BookSourceError("qBittorrent didn't accept the API key. It needs qBittorrent 5.2 or newer.")
            return
        try:
            r = await self.client.post(
                f"{self.base}/api/v2/auth/login",
                data={
                    "username": self.cfg.get("qbittorrent_username") or "",
                    "password": self.cfg.get("qbittorrent_password") or "",
                },
            )
        except httpx.HTTPError as exc:
            raise BookSourceError(f"Couldn't reach qBittorrent: {exc}") from exc
        if r.status_code >= 400 or r.text.strip() == "Fails.":
            raise BookSourceError("qBittorrent rejected the login")

    async def add(self, payload: dict[str, Any], tag: str) -> None:
        await self.login()
        # 409 = exists already; anything else surfaces on the add below.
        await self.client.post(
            f"{self.base}/api/v2/torrents/createCategory", data={"category": "trove"}
        )
        data = {"category": "trove", "tags": tag}
        files = None
        url = payload.get("magnet")
        if not url and payload.get("download_url"):
            # Fetch the .torrent ourselves: Prowlarr links may not be reachable
            # from the client, and some redirect to a magnet link.
            async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as c:
                r = await c.get(payload["download_url"])
            loc = r.headers.get("location", "")
            if r.is_redirect and loc.startswith("magnet:"):
                url = loc
            elif r.is_success:
                files = {"torrents": ("release.torrent", r.content, "application/x-bittorrent")}
            else:
                raise BookSourceError(f"Couldn't fetch the torrent ({r.status_code})")
        if url:
            data["urls"] = url
        r = await self.client.post(f"{self.base}/api/v2/torrents/add", data=data, files=files)
        if r.status_code >= 400 or r.text.strip() == "Fails.":
            raise BookSourceError(f"qBittorrent refused the torrent: {r.text[:200]}")

    async def by_tag(self, tag: str) -> list[dict[str, Any]]:
        await self.login()
        r = await self.client.get(f"{self.base}/api/v2/torrents/info", params={"tag": tag})
        r.raise_for_status()
        return r.json()

    async def remove(self, tag: str) -> None:
        """Take out what Trove added under this tag, with what was downloaded of it."""
        hashes = [t["hash"] for t in await self.by_tag(tag) if t.get("hash")]
        if hashes:
            r = await self.client.post(f"{self.base}/api/v2/torrents/delete",
                                       data={"hashes": "|".join(hashes), "deleteFiles": "true"})
            r.raise_for_status()


async def remove_from_client(cfg: dict[str, Any], service: str | None, ref: str | None) -> None:
    """Take a canceled request out of the download client, files included."""
    if not ref:
        return
    try:
        if service == "qbittorrent" and cfg.get("qbittorrent_url"):
            async with _Qbit(cfg) as qb:
                await qb.remove(ref)
        elif service == "sabnzbd" and cfg.get("sabnzbd_url"):
            for mode in ("queue", "history"):
                await _sab(cfg, {"mode": mode, "name": "delete", "value": ref, "del_files": 1})
    except (httpx.HTTPError, ValueError) as exc:
        raise BookSourceError(f"{service} didn't answer as expected: {exc}") from exc


# -- SABnzbd -------------------------------------------------------------------------


async def _sab(cfg: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    params = {**params, "apikey": cfg.get("sabnzbd_api_key") or "", "output": "json"}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.get(cfg["sabnzbd_url"].rstrip("/") + "/api", params=params)
    except httpx.HTTPError as exc:
        raise BookSourceError(f"Couldn't reach SABnzbd: {exc}") from exc
    if r.status_code >= 400:
        raise BookSourceError(f"SABnzbd said {r.status_code}")
    data = r.json()
    if isinstance(data, dict) and data.get("error"):
        raise BookSourceError(f"SABnzbd: {data['error']}")
    return data


async def _sab_add(cfg: dict[str, Any], payload: dict[str, Any], request_id: int) -> str:
    data = await _sab(
        cfg,
        {
            "mode": "addurl",
            "name": payload.get("download_url"),
            "cat": "trove",
            "nzbname": f"trove-{request_id}",
        },
    )
    ids = data.get("nzo_ids") or []
    if not data.get("status") or not ids:
        raise BookSourceError("SABnzbd didn't accept the NZB")
    return ids[0]


# -- watching downloads ----------------------------------------------------------------


def _local(cfg: dict[str, Any], client_path: str) -> Path | None:
    """The client's path for a finished download, as Trove sees it."""
    p = Path(client_path)
    if p.exists():
        return p
    base = Path(cfg.get("client_download_path") or "/downloads")
    for candidate in (base / p.name, base / "trove" / p.name):
        if candidate.exists():
            return candidate
    return None


def _audiobook_folder(files: list[Path], author: str | None, title: str) -> tuple[str, str]:
    """The author and book an audiobook is filed under. A release found by its name
    comes with no author, so its own files say who wrote it and what it's called."""
    if (author or "").strip():
        return safe_name(author or ""), safe_name(title)
    import mutagen

    for f in files[:5]:
        try:
            tags = mutagen.File(f, easy=True) or {}
        except Exception:  # noqa: BLE001 - damaged files raise all sorts
            continue

        def one(*keys: str, tags: Any = tags) -> str:
            return next((str(v).strip() for k in keys for v in (tags.get(k) or []) if str(v).strip()), "")

        if who := one("albumartist", "artist"):
            return safe_name(who), safe_name(one("album") or title)
    return "Unknown Author", safe_name(title)


def import_download(
    source: Path, library: Library, kind: str, author: str | None, title: str
) -> int:
    """Copy the useful files of a finished download into the library."""
    files = [source] if source.is_file() else [p for p in sorted(source.rglob("*")) if p.is_file()]
    if kind == "audiobook":
        wanted = [p for p in files if p.suffix.lower() in AUDIO_EXTS]
        extras = [p for p in files if p.suffix.lower() in (".jpg", ".jpeg", ".png")]
        dest = Path(library.path).joinpath(*_audiobook_folder(wanted, author, title))
    else:
        by_ext = {p.suffix.lower(): p for p in files if p.suffix.lower() in EBOOK_EXTS}
        best = next(
            (by_ext[e] for e in (".epub", ".azw3", ".mobi", ".pdf", ".fb2") if e in by_ext), None
        )
        wanted, extras = ([best] if best else []), []
        dest = Path(library.path) / safe_name(author or "Unknown Author")
    if not wanted:
        raise BookSourceError("The download finished but had no usable files")
    dest.mkdir(parents=True, exist_ok=True)
    names = [f.name for f in wanted]
    for f in wanted + extras[:1]:
        name = f.name if kind == "audiobook" else safe_name(title) + f.suffix.lower()
        if kind == "audiobook" and names.count(f.name) > 1:
            # CD1/01.mp3 and CD2/01.mp3 are two parts of one book.
            name = " - ".join(f.relative_to(source).parts)
        target = dest / name
        if not target.exists():
            shutil.copy2(f, target)
    return len(wanted)


async def _still_wanted(session: AsyncSession, req: MediaRequest) -> bool:
    """False when it was canceled or deleted while the download client was asked about it.
    It's then let go of, so what was learned about it isn't written over that."""
    with session.no_autoflush:
        status = await session.scalar(select(MediaRequest.status).where(MediaRequest.id == req.id))
    if status == "processing" and not is_busy(req.id):
        return True
    session.expunge(req)
    return False


async def poll_clients() -> None:
    from trove.db import session_scope
    from trove.sources import settings as source_settings

    async with session_scope() as session:
        cfg = await source_settings.load(session)
        rows = await session.execute(
            select(MediaRequest).where(
                MediaRequest.status == "processing",
                MediaRequest.service.in_(("qbittorrent", "sabnzbd")),
            )
        )
        for req in list(rows.scalars()):
            try:
                done_path = await _finished_path(cfg, req)
                if not await _still_wanted(session, req):
                    continue
                if done_path is None:
                    continue
                local = _local(cfg, done_path)
                if local is None:
                    req.status = "failed"
                    req.note = (
                        f"Downloaded to {done_path}, but Trove can't see that path. Mount the "
                        "client's download folder into Trove (Settings → Sources)."
                    )
                    continue
                library = await _destination(session, cfg, req.kind)
                if is_busy(req.id):  # being canceled this very moment
                    session.expunge(req)
                    continue
                with busy(req.id, saved=True):
                    count = await asyncio.to_thread(
                        import_download, local, library, req.kind, req.creator, req.title
                    )
                    req.service = f"{req.service} (imported)"
                    req.note = f"Imported {count} file(s) into {library.name}"
                    await session.commit()
                await _rescan(library.id)
            except BookSourceError as exc:
                if await _still_wanted(session, req):
                    req.status, req.note = "failed", str(exc)
            except Exception:  # noqa: BLE001
                log.exception("checking download for request %s failed", req.id)


async def _finished_path(cfg: dict[str, Any], req: MediaRequest) -> str | None:
    if req.service == "qbittorrent" and cfg.get("qbittorrent_url"):
        async with _Qbit(cfg) as qb:
            torrents = await qb.by_tag(req.external_ref or "")
        if not torrents:
            return None
        t = torrents[0]
        req.note = f"qBittorrent: {round((t.get('progress') or 0) * 100)}% ({t.get('state')})"
        if (t.get("progress") or 0) >= 1.0:
            return t.get("content_path") or str(Path(t.get("save_path", "")) / t.get("name", ""))
        if t.get("state") in ("error", "missingFiles"):
            raise BookSourceError(f"qBittorrent reports {t.get('state')}")
        return None
    if req.service == "sabnzbd" and cfg.get("sabnzbd_url"):
        history = await _sab(cfg, {"mode": "history", "limit": 100})
        for slot in (history.get("history") or {}).get("slots", []):
            if slot.get("nzo_id") == req.external_ref:
                if slot.get("status") == "Completed":
                    return slot.get("storage")
                if slot.get("status") == "Failed":
                    raise BookSourceError(
                        f"SABnzbd: {slot.get('fail_message') or 'download failed'}"
                    )
        queue = await _sab(cfg, {"mode": "queue"})
        for slot in (queue.get("queue") or {}).get("slots", []):
            if slot.get("nzo_id") == req.external_ref:
                req.note = f"SABnzbd: {slot.get('percentage', '0')}%"
        return None
    return None
