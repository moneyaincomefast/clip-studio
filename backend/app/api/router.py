"""Aggregate API router. New feature routers get included here."""

from __future__ import annotations

from fastapi import APIRouter

from app.api import clips, health, imports, jobs, projects, ws

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(projects.router)
api_router.include_router(imports.router)
api_router.include_router(jobs.router)
api_router.include_router(clips.router)

ws_router = ws.router
