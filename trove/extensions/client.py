"""GraphQL client for the embedded extension engine (Suwayomi-Server)."""

from __future__ import annotations

import asyncio
import logging

import httpx

from trove.extensions.runtime import BASE, EngineUnavailable

log = logging.getLogger(__name__)
TIMEOUT = httpx.Timeout(90.0)

EXT_FIELDS = "pkgName name lang versionName isInstalled hasUpdate isObsolete iconUrl storeIndexUrl contentWarning"


class ExtensionError(Exception):
    pass


async def gql(query: str, variables: dict | None = None) -> dict:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.post(f"{BASE}/api/graphql", json={"query": query, "variables": variables or {}})
    except httpx.ConnectError as exc:
        raise EngineUnavailable("The extension engine isn't running") from exc
    except httpx.HTTPError as exc:
        raise ExtensionError(f"Extension engine error: {exc}") from exc
    if r.status_code >= 400:
        raise ExtensionError(f"Extension engine said {r.status_code}: {r.text[:200]}")
    body = r.json()
    if body.get("errors"):
        raise ExtensionError("; ".join(e.get("message", "?") for e in body["errors"])[:400])
    return body.get("data") or {}


# -- stores (repositories) -------------------------------------------------------


async def stores() -> list[dict]:
    data = await gql("{ extensionStores { nodes { name indexUrl } } }")
    return (data.get("extensionStores") or {}).get("nodes") or []


async def add_store(url: str) -> dict:
    url = url.strip()
    if not url.startswith(("https://", "http://")):
        raise ExtensionError("Enter the repository's http(s) URL")
    data = await gql(
        "mutation($u: String!) { addExtensionStore(input: {indexUrl: $u}) "
        "{ extensionStore { name indexUrl } } }",
        {"u": url},
    )
    await refresh_extensions()
    return (data.get("addExtensionStore") or {}).get("extensionStore") or {}


async def remove_store(url: str) -> None:
    await gql(
        "mutation($u: String!) { removeExtensionStore(input: {indexUrl: $u}) { clientMutationId } }",
        {"u": url},
    )


# -- extensions ------------------------------------------------------------------


async def refresh_extensions() -> None:
    await gql("mutation { fetchExtensions(input: {}) { clientMutationId } }")


async def extensions() -> list[dict]:
    data = await gql(f"{{ extensions {{ nodes {{ {EXT_FIELDS} }} }} }}")
    return (data.get("extensions") or {}).get("nodes") or []


async def change_extension(pkg: str, action: str) -> dict:
    if action not in ("install", "update", "uninstall"):
        raise ExtensionError("Unknown action")
    data = await gql(
        "mutation($id: String!) { updateExtension(input: {id: $id, patch: {"
        + action
        + ": true}}) { extension { "
        + EXT_FIELDS
        + " } } }",
        {"id": pkg},
    )
    return (data.get("updateExtension") or {}).get("extension") or {}


async def icon(pkg: str) -> tuple[bytes, str]:
    import re

    if not re.fullmatch(r"[A-Za-z0-9._-]{1,200}", pkg or ""):
        raise ValueError("bad extension id")
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get(f"{BASE}/api/v1/extension/icon/{pkg}")
    if r.status_code != 200:
        raise ExtensionError("No icon")
    return r.content, r.headers.get("content-type", "image/png")


async def thumbnail(manga_id: int) -> tuple[bytes, str]:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get(f"{BASE}/api/v1/manga/{int(manga_id)}/thumbnail")
    if r.status_code != 200:
        raise ExtensionError("No thumbnail")
    return r.content, r.headers.get("content-type", "image/jpeg")


# -- sources, search, downloads ------------------------------------------------------


async def sources() -> list[dict]:
    data = await gql("{ sources { nodes { id name lang displayName isNsfw } } }")
    return [s for s in (data.get("sources") or {}).get("nodes") or [] if str(s.get("id")) != "0"]


async def search(q: str, languages: list[str], nsfw: bool, max_sources: int = 12) -> tuple[list[dict], list[str]]:
    # Every installed source is searched: installing an extension is the
    # admin's choice, and many sites carry a mixed-content flag.
    wanted = [
        s
        for s in await sources()
        if not languages
        or (s.get("lang") or "").lower() in languages
        or s.get("lang") in ("all", "multi")
    ][:max_sources]
    errors: list[str] = []
    sem = asyncio.Semaphore(4)

    async def one(src: dict) -> list[dict]:
        async with sem:
            try:
                data = await asyncio.wait_for(gql(
                    "mutation($s: LongString!, $q: String) { fetchSourceManga(input: "
                    "{source: $s, type: SEARCH, page: 1, query: $q}) "
                    "{ mangas { id title thumbnailUrl author description status } } }",
                    {"s": str(src["id"]), "q": q},
                ), timeout=45)
            except (ExtensionError, TimeoutError) as exc:
                errors.append(f"{src.get('displayName') or src.get('name')}: {exc or 'timed out'}")
                return []
        mangas = ((data.get("fetchSourceManga") or {}).get("mangas") or [])[:10]
        return [
            {
                "id": f"ext:{src['id']}:{m['id']}",
                "title": m.get("title", ""),
                "creator": m.get("author") or "",
                "year": None,
                "cover": f"/api/v1/sources/extensions/thumbnail/{m['id']}",
                "subtitle": " · ".join(x for x in (src.get("displayName") or src.get("name"), (m.get("status") or "").lower().replace("_", " ") or None) if x),
                "payload": {
                    "source": f"suwayomi:{src['id']}",
                    "manga_id": str(m["id"]),
                    "source_name": src.get("displayName") or src.get("name"),
                    "description": (m.get("description") or "")[:400],
                },
            }
            for m in mangas
        ]

    results: list[dict] = []
    for chunk in await asyncio.gather(*(one(s) for s in wanted)):
        results.extend(chunk)
    return results, errors


async def manga_info(manga_id: int) -> dict:
    data = await gql("query($id: Int!) { manga(id: $id) { id title thumbnailUrl } }", {"id": int(manga_id)})
    return data.get("manga") or {}


async def follow_sync(manga_id: int) -> tuple[int, int]:
    """Add to the engine's library, refresh chapters, queue the missing ones.
    Returns (downloaded, total)."""
    mid = int(manga_id)
    await gql("mutation($id: Int!) { updateManga(input: {id: $id, patch: {inLibrary: true}}) { manga { id } } }", {"id": mid})
    data = await gql(
        "mutation($id: Int!) { fetchChapters(input: {mangaId: $id}) { chapters { id isDownloaded } } }",
        {"id": mid},
    )
    chapters = (data.get("fetchChapters") or {}).get("chapters") or []
    missing = [c["id"] for c in chapters if not c.get("isDownloaded")]
    if missing:
        await gql(
            "mutation($ids: [Int!]!) { enqueueChapterDownloads(input: {ids: $ids}) { clientMutationId } }",
            {"ids": missing},
        )
        await gql("mutation { startDownloader(input: {}) { clientMutationId } }")
    return len(chapters) - len(missing), len(chapters)


async def progress(manga_id: int) -> tuple[int, int]:
    data = await gql(
        "query($id: Int!) { manga(id: $id) { chapters { nodes { isDownloaded } } } }", {"id": int(manga_id)}
    )
    nodes = (((data.get("manga") or {}).get("chapters")) or {}).get("nodes") or []
    return sum(1 for n in nodes if n.get("isDownloaded")), len(nodes)


# -- library-only reading -----------------------------------------------------------


async def chapters(manga_id: int, refresh: bool = True) -> list[dict]:
    """Every chapter the source lists: id, name, chapterNumber, isDownloaded, index."""
    if refresh:
        data = await gql(
            "mutation($id: Int!) { fetchChapters(input: {mangaId: $id}) "
            "{ chapters { id name chapterNumber isDownloaded sourceOrder scanlator uploadDate } } }",
            {"id": int(manga_id)},
        )
        return (data.get("fetchChapters") or {}).get("chapters") or []
    data = await gql(
        "query($id: Int!) { manga(id: $id) { chapters { nodes "
        "{ id name chapterNumber isDownloaded sourceOrder scanlator uploadDate } } } }",
        {"id": int(manga_id)},
    )
    return (((data.get("manga") or {}).get("chapters")) or {}).get("nodes") or []


async def add_to_library(manga_id: int) -> None:
    await gql(
        "mutation($id: Int!) { updateManga(input: {id: $id, patch: {inLibrary: true}}) { manga { id } } }",
        {"id": int(manga_id)},
    )


async def download(chapter_ids: list[int]) -> None:
    if not chapter_ids:
        return
    await gql(
        "mutation($ids: [Int!]!) { enqueueChapterDownloads(input: {ids: $ids}) { clientMutationId } }",
        {"ids": [int(i) for i in chapter_ids]},
    )
    await gql("mutation { startDownloader(input: {}) { clientMutationId } }")


_page_cache: dict[int, list[str]] = {}


_page_fetches: dict[int, asyncio.Task] = {}


async def _fetch_pages(cid: int) -> list[str]:
    data = await gql(
        "mutation($id: Int!) { fetchChapterPages(input: {chapterId: $id}) { pages } }", {"id": cid}
    )
    pages = (data.get("fetchChapterPages") or {}).get("pages") or []
    if len(_page_cache) > 200:
        _page_cache.clear()
    if pages:
        _page_cache[cid] = pages
    return pages


async def chapter_pages(chapter_id: int, wait: float | None = None) -> list[str]:
    """Page URLs (engine-relative) for a chapter, fetched from the source if needed.

    Requests for the same chapter share one fetch. With `wait`, gives up after
    that many seconds (TimeoutError) but lets the fetch finish in the background,
    so trying again a little later is instant.
    """
    cid = int(chapter_id)
    if cid in _page_cache:
        return _page_cache[cid]
    task = _page_fetches.get(cid)
    if task is None or task.done():
        task = asyncio.ensure_future(_fetch_pages(cid))
        _page_fetches[cid] = task
        task.add_done_callback(lambda _t, c=cid: _page_fetches.pop(c, None) if _page_fetches.get(c) is _t else None)
    if wait is None:
        return await asyncio.shield(task)
    return await asyncio.wait_for(asyncio.shield(task), wait)


async def page_image(chapter_id: int, index: int) -> tuple[bytes, str]:
    pages = await chapter_pages(chapter_id)
    if index < 0 or index >= len(pages):
        raise IndexError(index)
    url = pages[index]
    if not url.startswith("/"):
        raise ExtensionError("Unexpected page address")
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.get(f"{BASE}{url}")
    if r.status_code != 200:
        raise ExtensionError(f"Page {index + 1} failed ({r.status_code})")
    return r.content, r.headers.get("content-type", "image/jpeg")
