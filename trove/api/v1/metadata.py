"""Provider connections, metadata search, and manual matching.

Providers are plugged in per instance: none is connected out of the box, and
every endpoint that would contact one first checks the connection and returns
409 with an actionable message if it is missing. Nothing here is ever triggered
by a scan.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove.api.deps import current_admin, current_user, item_editor
from trove.db import get_session
from trove.metadata import EnrichmentService, HardcoverClient, ProviderError, ProviderUnavailable
from trove.metadata.providers import (
    ProviderNotConnected,
    ProviderRegistry,
    get_spec,
    verify,
)
from trove.models import Item, ItemCredit, MediaType, User, UserIntegration
from trove.schemas import (
    ApplyMatchRequest,
    IntegrationIn,
    IntegrationOut,
    MatchOut,
    ProviderConnectIn,
    ProviderEnableIn,
    ProviderFieldOut,
    ProviderOut,
    ProviderTestOut,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/metadata", tags=["metadata"])


# -- provider connections (per instance) -----------------------------------


@router.get("/providers", response_model=list[ProviderOut])
async def list_providers(
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> list[ProviderOut]:
    """Every provider Trove can talk to, with this instance's connection state.

    Driven entirely by the registry, so a newly added provider appears in the UI
    without any frontend change.
    """
    registry = ProviderRegistry(session)
    out = []
    for state in await registry.states(user.id):
        spec = state.spec
        out.append(
            ProviderOut(
                name=spec.name,
                label=spec.label,
                summary=spec.summary,
                docs_url=spec.docs_url,
                notes=spec.notes,
                media_types=list(spec.media_types),
                fields=[
                    ProviderFieldOut(
                        name=f.name,
                        label=f.label,
                        secret=f.secret,
                        required=f.required,
                        placeholder=f.placeholder,
                        help=f.help,
                    )
                    for f in spec.fields
                ],
                requires_credentials=spec.requires_credentials,
                supports_user_accounts=spec.supports_user_accounts,
                supports_reading_sync=spec.supports_reading_sync,
                connected=state.connected,
                enabled=state.enabled,
                account_label=state.account_label,
                last_verified_at=state.last_verified_at,
                last_error=state.last_error,
                undecryptable=state.undecryptable,
                user_linked=state.user_linked,
            )
        )
    return out


@router.post("/providers/{provider}/test", response_model=ProviderTestOut)
async def test_provider(
    provider: str,
    payload: ProviderConnectIn,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
) -> ProviderTestOut:
    """Check credentials without storing them.

    Lets an operator confirm a token before committing it, and is the only place
    an unconnected provider is contacted on purpose.
    """
    spec = _spec(provider)
    credentials = dict(payload.credentials)
    if spec.requires_credentials and not any(credentials.values()):
        # Fall back to what is already stored, so "Test" works on a saved connection.
        credentials = await ProviderRegistry(session).credentials(spec.name)
    try:
        label = await verify(spec.name, credentials)
    except (ProviderUnavailable, ProviderError) as exc:
        return ProviderTestOut(ok=False, detail=str(exc))
    return ProviderTestOut(ok=True, account_label=label)


@router.put("/providers/{provider}", response_model=ProviderOut)
async def connect_provider(
    provider: str,
    payload: ProviderConnectIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_admin),
) -> ProviderOut:
    """Plug a provider into this instance.

    Credentials are verified before they are stored, so a bad token fails here
    rather than as silent enrichment failures later.
    """
    spec = _spec(provider)
    registry = ProviderRegistry(session)

    # Blank fields mean "keep what is stored"; the registry merges before it
    # validates. Verification still needs the full set, so read it back here.
    submitted = {k: v for k, v in payload.credentials.items() if v}
    credentials = {**await registry.credentials(spec.name), **submitted}

    # Check declared fields before attempting to verify, so a missing token
    # reports "Hardcover needs: Personal access token" rather than whatever the
    # provider client happens to say when handed an empty string.
    missing = [f.label for f in spec.fields if f.required and not credentials.get(f.name)]
    if missing:
        raise HTTPException(status_code=400, detail=f"{spec.label} needs: {', '.join(missing)}")

    label: str | None = None
    busy: str | None = None
    if payload.enabled:
        try:
            label = await verify(spec.name, credentials)
        except ProviderUnavailable as exc:
            # Rate limits and outages are temporary (Google Books answers 429 to
            # key-less servers on shared IPs): save the settings and say why
            # the check couldn't finish, rather than refusing to connect.
            busy = f"Saved, but the check couldn't finish: {exc}"
        except ProviderError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        await registry.connect(spec.name, credentials, enabled=payload.enabled, account_label=label)
    except ProviderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if busy:
        await registry.record_error(spec.name, busy)
    await session.commit()
    return await _one(session, spec.name, user.id)


@router.patch("/providers/{provider}", response_model=ProviderOut)
async def set_provider_enabled(
    provider: str,
    payload: ProviderEnableIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_admin),
) -> ProviderOut:
    """Turn a connected provider on or off without discarding its credentials."""
    spec = _spec(provider)
    registry = ProviderRegistry(session)
    try:
        await registry.set_enabled(spec.name, payload.enabled)
    except ProviderNotConnected as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    return await _one(session, spec.name, user.id)


@router.delete("/providers/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_provider(
    provider: str,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
) -> None:
    """Forget a provider entirely, credentials included."""
    spec = _spec(provider)
    await ProviderRegistry(session).disconnect(spec.name)
    await session.commit()


def _spec(provider: str):
    try:
        return get_spec(provider)
    except ProviderError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


async def _one(session: AsyncSession, name: str, user_id: int) -> ProviderOut:
    for item in await list_providers(session, await session.get(User, user_id)):
        if item.name == name:
            return item
    raise HTTPException(status_code=404, detail=f"Unknown provider {name!r}")


@router.get("/search", response_model=list[MatchOut])
async def search_metadata(
    title: str = Query(min_length=1),
    author: str | None = None,
    media_type: MediaType = MediaType.BOOK,
    limit: int = Query(default=5, ge=1, le=25),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> list[MatchOut]:
    service = EnrichmentService(session)
    try:
        matches = await service.search(media_type, title, author, limit, user_id=user.id)
    except ProviderNotConnected as exc:
        raise _not_connected(exc) from exc
    await session.commit()  # persist the cache entry
    return [MatchOut(**_match_fields(m)) for m in matches]


@router.get("/items/{item_id}/matches")
async def item_matches(
    item_id: int,
    q: str | None = Query(default=None, max_length=300),
    author: str | None = Query(default=None, max_length=200),
    provider: str | None = None,
    providers: str | None = Query(default=None, description="Comma-separated: only ask these sources"),
    isbn: str | None = Query(default=None, max_length=20),
    with_errors: bool = Query(default=False, description="Return {matches, errors} instead of a list"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    """Search every enabled provider for this item (or a custom title/author)."""
    item = await _load_item(session, item_id)
    service = EnrichmentService(session)
    if author is None and not q:
        author = next((a.name for a in item.authors), None)
    title = q or (
        item.series.name if (item.series and item.media_type == MediaType.COMIC) else item.title
    )
    try:
        available = await service.providers_for(item.media_type, user.id, item.library_id)
        chosen = [p for p in (providers or "").split(",") if p] or None
        matches = await service.search(item.media_type, title, author or None, 8,
                                       user_id=user.id, provider=provider, library_id=item.library_id,
                                       providers=chosen, isbn=isbn if isbn is not None else item.isbn13)
    except ProviderNotConnected as exc:
        raise _not_connected(exc) from exc
    await session.commit()
    out = [MatchOut(**_match_fields(m)) for m in matches[:40]]
    if with_errors:
        from collections import Counter

        from trove.metadata.service import provider_label

        counts = Counter(m.provider for m in matches[:40])
        return {"matches": out, "errors": list(dict.fromkeys(service.errors)),
                "sources": [{"name": n, "label": provider_label(n), "count": counts.get(n, 0),
                             "searched": chosen is None or n in chosen} for n in available]}
    return out


@router.post("/items/{item_id}/autofill")
async def autofill_item(
    item_id: int,
    q: str | None = Query(default=None, max_length=300),
    author: str | None = Query(default=None, max_length=200),
    providers: str | None = None,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(item_editor),
) -> dict:
    """BookOrbit's Auto-fill: take the best match from each chosen source, in
    order, and use it only to fill fields the book is missing."""
    import asyncio

    item = await _load_item(session, item_id)
    service = EnrichmentService(session)
    if author is None and not q:
        author = next((a.name for a in item.authors), None)
    title = q or (item.series.name if (item.series and item.media_type == MediaType.COMIC) else item.title)
    chosen = [p for p in (providers or "").split(",") if p] or None
    try:
        matches = await service.search(item.media_type, title, author or None, 5, user_id=user.id,
                                       library_id=item.library_id, providers=chosen, isbn=item.isbn13)
    except ProviderNotConnected as exc:
        raise _not_connected(exc) from exc
    used: list[str] = []
    best: dict[str, object] = {}
    for m in matches:
        if m.confidence >= 0.6 and m.provider not in best:
            best[m.provider] = m
    for name, m in list(best.items())[:4]:
        try:
            full = await asyncio.wait_for(service.get(name, m.remote_id, user.id, item.media_type), 30) or m
            await asyncio.wait_for(service.apply(item, full, force=False), 45)
            used.append(name)
        except Exception as exc:  # noqa: BLE001 - one source never stops the rest
            log.info("autofill from %s failed: %s", name, exc)
    await session.commit()
    if not used:
        raise HTTPException(404, "No source had a confident match to fill from. Pick one from the results instead.")
    from trove.metadata.service import provider_label

    return {"filled_from": [provider_label(n) for n in used]}


@router.post("/items/{item_id}/apply", response_model=MatchOut)
async def apply_match(
    item_id: int,
    payload: ApplyMatchRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(item_editor),
) -> MatchOut:
    """Apply a specific provider record the user picked.

    `force=True`: an explicit choice overrides both the confidence threshold and
    any values read from the file.
    """
    item = await _load_item(session, item_id)
    service = EnrichmentService(session)
    _spec(payload.provider)
    import asyncio

    try:
        match = await asyncio.wait_for(service.get(payload.provider, payload.remote_id, user.id, item.media_type), 45)
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="The provider took too long to answer; try again") from exc
    except ProviderNotConnected as exc:
        raise _not_connected(exc) from exc
    except ProviderUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if match is None:
        raise HTTPException(status_code=404, detail="Provider has no record with that id")
    match.confidence = 1.0
    try:
        await asyncio.wait_for(service.apply(item, match, force=payload.mode == "replace"), 60)
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Applying took too long (cover download?); try again") from exc
    await session.commit()
    return MatchOut(**_match_fields(match))


@router.post("/items/{item_id}/refresh", response_model=MatchOut | None)
async def refresh_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(item_editor),
) -> MatchOut | None:
    """Re-pull metadata: from the record it was matched to, else a fresh match."""
    item = await _load_item(session, item_id)
    service = EnrichmentService(session)
    match = None
    try:
        if item.metadata_source and ":" in item.metadata_source:
            provider, remote_id = item.metadata_source.split(":", 1)
            match = await service.get(provider, remote_id, user.id, item.media_type)
        if match is None:
            match = await service.match_item(item, user.id)
    except ProviderNotConnected as exc:
        raise _not_connected(exc) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if match is None:
        raise HTTPException(status_code=404, detail="No match found. Try Find metadata with a different title.")
    if match.confidence < 0.5 and not item.metadata_source:
        raise HTTPException(
            status_code=404,
            detail=f"Best match was “{match.title}”, which doesn't look right. Use Find metadata to pick one.",
        )
    match.confidence = 1.0
    await service.apply(item, match, force=True)
    await session.commit()
    return MatchOut(**_match_fields(match))


@router.post("/libraries/{library_id}/refresh")
async def refresh_library(
    library_id: int,
    background: BackgroundTasks,
    only_missing: bool = False,
    _: User = Depends(current_admin),
) -> dict:
    """Re-match every unlocked item (or only never-matched ones) in the background."""
    background.add_task(enrich_in_background, library_id, not only_missing)
    return {"queued": True}


async def enrich_in_background(library_id: int, refresh: bool = False) -> None:
    from trove import activity
    from trove.db import session_scope
    from trove.models import Library

    try:
        async with session_scope() as session:
            lib = await session.get(Library, library_id)
            with activity.task("metadata", "Fetching metadata",
                               await activity.label(session, library_id, lib.name if lib else None)) as t:
                t["cancellable"] = True
                if lib is not None and lib.media_type == MediaType.MUSIC:
                    from trove.music.details import fill_library

                    applied = await fill_library(session, lib, refresh, t)
                else:
                    applied = await EnrichmentService(session).enrich_library(
                        library_id, None, limit=5000, refresh=refresh, task=t
                    )
        log.info("metadata for library %s: %d item(s) updated", library_id, applied)
    except activity.Cancelled:
        log.info("metadata for library %s cancelled", library_id)
    except ProviderNotConnected as exc:
        log.info("metadata for library %s skipped: %s", library_id, exc)
    except Exception:  # noqa: BLE001
        log.exception("metadata refresh for library %s failed", library_id)


async def refresh_items_in_background(item_ids: list[int], user_id: int) -> None:
    from trove import activity
    from trove.db import session_scope

    try:
        async with session_scope() as session:
            with activity.task("metadata", "Refreshing metadata", f"{len(item_ids)} selected") as t:
                t["cancellable"] = True
                applied = await EnrichmentService(session).enrich_library(
                    0, user_id, limit=len(item_ids), refresh=True, task=t, item_ids=item_ids)
        log.info("metadata refresh of %d selected: %d updated", len(item_ids), applied)
    except activity.Cancelled:
        log.info("metadata refresh of selected items cancelled")
    except ProviderNotConnected as exc:
        log.info("metadata refresh skipped: %s", exc)
    except Exception:  # noqa: BLE001
        log.exception("metadata refresh of selected items failed")


class RefreshIn(BaseModel):
    item_ids: list[int]


@router.post("/items/refresh-metadata", status_code=202)
async def refresh_selected(body: RefreshIn, background: BackgroundTasks, user: User = Depends(current_admin)) -> dict:
    """Look up metadata again for these books (the library's multi-select)."""
    ids = list(dict.fromkeys(body.item_ids))[:2000]
    if not ids:
        raise HTTPException(400, "Pick at least one book")
    background.add_task(refresh_items_in_background, ids, user.id)
    return {"queued": len(ids)}


@router.post("/libraries/{library_id}/enrich")
async def enrich_library(
    library_id: int,
    limit: int = Query(default=200, ge=1, le=1000),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_admin),
) -> dict:
    try:
        applied = await EnrichmentService(session).enrich_library(library_id, user.id, limit)
    except ProviderNotConnected as exc:
        raise _not_connected(exc) from exc
    return {"applied": applied}


# -- provider accounts -----------------------------------------------------


@router.get("/integrations", response_model=list[IntegrationOut])
async def list_integrations(
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> list[IntegrationOut]:
    rows = await session.execute(select(UserIntegration).where(UserIntegration.user_id == user.id))
    return [IntegrationOut.model_validate(i) for i in rows.scalars()]


@router.put("/integrations", response_model=IntegrationOut)
async def upsert_integration(
    payload: IntegrationIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> IntegrationOut:
    """Store a provider token, verifying it before saving.

    Verifying up front means a bad token surfaces here rather than as silent
    sync failures days later.
    """
    if payload.provider != "hardcover":
        raise HTTPException(status_code=400, detail="Only 'hardcover' is supported")

    try:
        async with HardcoverClient(payload.access_token) as client:
            profile = await client.me()
    except ProviderUnavailable as exc:
        raise HTTPException(status_code=400, detail=f"Token rejected: {exc}") from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if not profile:
        raise HTTPException(status_code=400, detail="Token is valid but returned no account")

    integration = await session.scalar(
        select(UserIntegration).where(
            UserIntegration.user_id == user.id, UserIntegration.provider == payload.provider
        )
    )
    if integration is None:
        integration = UserIntegration(user_id=user.id, provider=payload.provider)
    integration.access_token = payload.access_token
    integration.remote_user_id = str(profile.get("id"))
    integration.remote_username = profile.get("username")
    integration.sync_progress = payload.sync_progress
    integration.enabled = True
    integration.last_error = None
    session.add(integration)
    await session.commit()
    await session.refresh(integration)
    return IntegrationOut.model_validate(integration)


@router.delete("/integrations/{provider}", status_code=204)
async def delete_integration(
    provider: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> None:
    integration = await session.scalar(
        select(UserIntegration).where(
            UserIntegration.user_id == user.id, UserIntegration.provider == provider
        )
    )
    if integration is not None:
        await session.delete(integration)
        await session.commit()


def _not_connected(exc: Exception) -> HTTPException:
    """409, not 500 or 503: the fix is a configuration change the user can make,
    so the UI can point them at Settings instead of showing a failure."""
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


async def _load_item(session: AsyncSession, item_id: int) -> Item:
    item = await session.get(
        Item,
        item_id,
        options=[
            selectinload(Item.credits).selectinload(ItemCredit.author),
            selectinload(Item.tags),
            selectinload(Item.series),
        ],
        # Load the relationships even if the item is already in the session.
        populate_existing=True,
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


def _match_fields(match) -> dict:
    from trove.metadata.providers import get_spec as _gs

    try:
        label = _gs(match.provider).label
    except ProviderError:
        label = match.provider
    return {
        "provider_label": label,
        "series_index": match.series_index,
        "subtitle": match.subtitle,
        "narrators": match.narrators,
        "artists": match.artists,
        "publisher": match.publisher,
        "page_count": match.page_count,
        "duration_seconds": match.duration_seconds,
        "isbn13": match.isbn13,
        "tags": match.tags,
        "provider": match.provider,
        "remote_id": match.remote_id,
        "title": match.title,
        "confidence": round(match.confidence, 3),
        "authors": match.authors,
        "description": match.description,
        "cover_url": match.cover_url,
        "published_at": match.published_at,
        "series_name": match.series_name,
    }
