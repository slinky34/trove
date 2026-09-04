"""Aggregates every versioned API router under /api/v1."""

from fastapi import APIRouter

from trove.api.v1 import auth, devices, items, libraries, metadata, progress

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(libraries.router)
api_router.include_router(items.router)
api_router.include_router(progress.router)
api_router.include_router(metadata.router)
api_router.include_router(devices.router)
