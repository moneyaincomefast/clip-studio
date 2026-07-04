"""Health endpoint verifying DB, Redis, ffmpeg, and Ollama."""

from __future__ import annotations

from fastapi import APIRouter

from app import __version__
from app.schemas.health import HealthResponse
from app.services.health import check_all

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    components = await check_all()
    overall = "ok" if all(c.status == "ok" for c in components.values()) else "degraded"
    return HealthResponse(status=overall, components=components, version=__version__)
