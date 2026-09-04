"""Kobo device registration (the user-facing half of Kobo sync)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_user
from trove.config import get_settings
from trove.crypto import generate_token, hash_token
from trove.db import get_session
from trove.models import KoboDevice, User
from trove.schemas import KoboDeviceCreated, KoboDeviceIn, KoboDeviceOut

router = APIRouter(prefix="/devices/kobo", tags=["devices"])


@router.get("", response_model=list[KoboDeviceOut])
async def list_devices(
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> list[KoboDeviceOut]:
    rows = await session.execute(
        select(KoboDevice).where(KoboDevice.user_id == user.id).order_by(KoboDevice.name)
    )
    return [KoboDeviceOut.model_validate(d) for d in rows.scalars()]


@router.post("", response_model=KoboDeviceCreated, status_code=status.HTTP_201_CREATED)
async def create_device(
    payload: KoboDeviceIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> KoboDeviceCreated:
    settings = get_settings()
    # The raw token exists only for the length of this request. Only its hash is
    # stored, so this response is the one and only chance to see the sync URL.
    token = generate_token()
    device = KoboDevice(user_id=user.id, name=payload.name, sync_token_hash=hash_token(token))
    session.add(device)
    await session.commit()
    await session.refresh(device)

    sync_url = f"{settings.external_url.rstrip('/')}/kobo/{token}"
    return KoboDeviceCreated(**KoboDeviceOut.model_validate(device).model_dump(), sync_url=sync_url)


@router.delete("/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_device(
    device_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> None:
    device = await session.get(KoboDevice, device_id)
    if device is None or device.user_id != user.id:
        raise HTTPException(status_code=404, detail="Device not found")
    await session.delete(device)
    await session.commit()
