"""Sync SQLAlchemy engine/session for Celery workers and CLI tools.

The API uses async sessions (app.core.db); workers are synchronous Celery
processes, so they get a plain engine on the psycopg driver.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def get_sync_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_engine(get_settings().sync_database_url, pool_pre_ping=True)
    return _engine


@contextmanager
def sync_session() -> Iterator[Session]:
    global _factory
    if _factory is None:
        _factory = sessionmaker(get_sync_engine(), expire_on_commit=False)
    session = _factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
