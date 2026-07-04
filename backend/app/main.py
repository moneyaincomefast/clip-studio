"""FastAPI application factory.

Serves the JSON API under /api and, when a production frontend build exists
(frontend/dist), the dashboard SPA at the root URL — so ./start.sh exposes the
whole app on a single port.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.router import api_router, ws_router
from app.config import PROJECT_ROOT, get_settings
from app.core.db import dispose_engine
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger

FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    logger = get_logger(__name__)
    settings = get_settings()
    for path in (
        settings.uploads_dir,
        settings.work_dir,
        settings.exports_dir,
        settings.models_dir,
    ):
        path.mkdir(parents=True, exist_ok=True)
    logger.info("startup", version=__version__, environment=settings.environment)
    yield
    await dispose_engine()
    logger.info("shutdown")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Clip Studio",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    register_exception_handlers(app)
    app.include_router(api_router)
    app.include_router(ws_router)

    # Media (uploads/exports/thumbnails) with Range support for video playback.
    data_dir = get_settings().resolve_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/api/media", StaticFiles(directory=data_dir), name="media")

    if FRONTEND_DIST.exists():
        app.mount(
            "/assets",
            StaticFiles(directory=FRONTEND_DIST / "assets"),
            name="assets",
        )

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa(full_path: str) -> FileResponse:
            candidate = (FRONTEND_DIST / full_path).resolve()
            if full_path and candidate.is_relative_to(FRONTEND_DIST) and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app


app = create_app()
