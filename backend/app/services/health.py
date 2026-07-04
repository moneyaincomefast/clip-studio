"""Checks that every local dependency the pipeline needs is reachable.

Used by both the /api/health endpoint and the `doctor` CLI so setup
verification and runtime health share one implementation.
"""

from __future__ import annotations

import asyncio
import shutil

import httpx
import redis.asyncio as aioredis
from sqlalchemy import text

from app.config import get_settings
from app.core.db import get_session_factory
from app.schemas.health import ComponentHealth


async def check_database() -> ComponentHealth:
    try:
        async with get_session_factory()() as session:
            await session.execute(text("SELECT 1"))
        return ComponentHealth(status="ok")
    except Exception as exc:  # pragma: no cover - depends on live services
        return ComponentHealth(status="error", detail=str(exc))


async def check_redis() -> ComponentHealth:
    client = aioredis.from_url(get_settings().redis_url, socket_connect_timeout=3)
    try:
        await client.ping()
        return ComponentHealth(status="ok")
    except Exception as exc:  # pragma: no cover
        return ComponentHealth(status="error", detail=str(exc))
    finally:
        await client.aclose()


async def check_ffmpeg() -> ComponentHealth:
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            return ComponentHealth(status="error", detail=f"{tool} not found on PATH")
    return ComponentHealth(status="ok")


async def check_ollama() -> ComponentHealth:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(f"{settings.ollama_base_url}/api/version")
            resp.raise_for_status()

            tags = await client.get(f"{settings.ollama_base_url}/api/tags")
            tags.raise_for_status()
            available = {m["name"] for m in tags.json().get("models", [])}
            wanted = settings.models.llm.model
            # Ollama normalizes bare names to ":latest".
            if wanted not in available and f"{wanted}:latest" not in available:
                return ComponentHealth(
                    status="error",
                    detail=f"model '{wanted}' not downloaded (run ./setup.sh)",
                )
        return ComponentHealth(status="ok")
    except httpx.HTTPError as exc:  # pragma: no cover
        return ComponentHealth(status="error", detail=f"Ollama unreachable: {exc}")


async def check_all() -> dict[str, ComponentHealth]:
    names = ["database", "redis", "ffmpeg", "ollama"]
    results = await asyncio.gather(check_database(), check_redis(), check_ffmpeg(), check_ollama())
    return dict(zip(names, results, strict=True))
