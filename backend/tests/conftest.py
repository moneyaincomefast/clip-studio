from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models import Base

# The app resolves ffmpeg/ffprobe from PATH; start.sh normally prepends the
# project bin/ dir, so do the same for bare `uv run pytest` invocations.
_BIN_DIR = Path(__file__).resolve().parents[2] / "bin"
if _BIN_DIR.is_dir():
    os.environ["PATH"] = f"{_BIN_DIR}{os.pathsep}{os.environ.get('PATH', '')}"


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """Fast, isolated in-memory database with the full schema."""
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()
