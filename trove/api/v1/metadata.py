"""Metadata search, manual matching, and provider account linking."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove.api.deps import current_user
from trove.db import get_session
from trove.metadata import EnrichmentService, HardcoverClient, ProviderError, ProviderUnavailable
from trove.metadata.mangaupdates import MangaUpdatesClient
from trove.models import Item, ItemCredit, MediaType, User, UserIntegration
from trove.schemas import ApplyMatchRequest, IntegrationIn, IntegrationOut, MatchOut

log = logging.getLogger(__name__)
router = APIRouter(prefix="/metadata", tags=["metadata"])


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
    matches = await service.search(media_type, title, author, limit, user_id=user.id)
    await session.commit()  # persist the cache entry
    return [MatchOut(**_match_fields(m)) for m in matches]


@router.get("/items/{item_id}/matches", response_model=list[MatchOut])
async def item_matches(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> list[MatchOut]:
    item = await _load_item(session, item_id)
    service = EnrichmentService(session)
    author = next((a.name for a in item.authors), None)
    title = item.series.name if (item.series and item.media_type == MediaType.COMIC) else item.title
    matches = await service.search(item.media_type, title, author, 8, user_id=user.id)
    await session.commit()
    return [MatchOut(**_match_fields(m)) for m in matches]


@router.post("/items/{item_id}/apply", response_model=MatchOut)
async def apply_match(
    item_id: int,
    payload: ApplyMatchRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> MatchOut:
    """Apply a specific provider record the user picked.

    `force=True`: an explicit choice overrides both the confidence threshold and
    any values read from the file.
    """
    item = await _load_item(session, item_id)
    service = EnrichmentService(session)

    try:
        if payload.provider == "mangaupdates":
            async with MangaUpdatesClient() as client:
                match = await client.get(payload.remote_id)
        elif payload.provider == "hardcover":
            token = await service.hardcover_token_for(user.id)
            if not token:
                raise HTTPException(
                    status_code=400,
                    detail="No Hardcover token. Link your account in Settings first.",
                )
            async with HardcoverClient(token) as client:
                match = await client.get(payload.remote_id)
        else:
            raise HTTPException(status_code=400, detail=f"Unknown provider {payload.provider!r}")
    except ProviderUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    if match is None:
        raise HTTPException(status_code=404, detail="Provider has no record with that id")

    match.confidence = 1.0
    await service.apply(item, match, force=True)
    await session.commit()
    return MatchOut(**_match_fields(match))


@router.post("/libraries/{library_id}/enrich")
async def enrich_library(
    library_id: int,
    limit: int = Query(default=200, ge=1, le=1000),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict:
    applied = await EnrichmentService(session).enrich_library(library_id, user.id, limit)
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


async def _load_item(session: AsyncSession, item_id: int) -> Item:
    item = await session.get(
        Item,
        item_id,
        options=[
            selectinload(Item.credits).selectinload(ItemCredit.author),
            selectinload(Item.tags),
            selectinload(Item.series),
        ],
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


def _match_fields(match) -> dict:
    return {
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
