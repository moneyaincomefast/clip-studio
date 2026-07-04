from __future__ import annotations

import httpx
import pytest

from app.main import create_app
from app.schemas.health import ComponentHealth


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def _get_health(monkeypatch: pytest.MonkeyPatch, components: dict[str, ComponentHealth]):
    async def fake_check_all() -> dict[str, ComponentHealth]:
        return components

    monkeypatch.setattr("app.api.health.check_all", fake_check_all)
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get("/api/health")


async def test_health_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    resp = await _get_health(
        monkeypatch,
        {name: ComponentHealth(status="ok") for name in ("database", "redis", "ffmpeg", "ollama")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert set(body["components"]) == {"database", "redis", "ffmpeg", "ollama"}


async def test_health_degraded(monkeypatch: pytest.MonkeyPatch) -> None:
    resp = await _get_health(
        monkeypatch,
        {
            "database": ComponentHealth(status="ok"),
            "redis": ComponentHealth(status="error", detail="connection refused"),
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["components"]["redis"]["detail"] == "connection refused"
