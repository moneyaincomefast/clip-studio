"""Job progress: DB state + Redis pub/sub events consumed by the WebSocket.

Workers call `JobProgressReporter` synchronously; the API's WS endpoint
subscribes with an async Redis client. Events go to both a per-job channel
and a global channel (for the dashboard queue view).
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import redis as redis_sync

from app.config import get_settings
from app.core.db_sync import sync_session
from app.models import Job, JobStatus

GLOBAL_CHANNEL = "jobs:events"


def job_channel(job_id: UUID | str) -> str:
    return f"jobs:{job_id}"


class JobProgressReporter:
    """Publishes stage/progress updates for one job. Throttles DB writes."""

    def __init__(self, job_id: UUID) -> None:
        self.job_id = job_id
        self._redis = redis_sync.from_url(get_settings().redis_url)
        self._last_db_write = 0.0
        self._last_progress = -1.0

    # -------------------------------------------------------------- lifecycle
    def start(self) -> None:
        self._set_db(status=JobStatus.RUNNING, started_at=datetime.now(UTC))
        self._publish({"event": "started"})

    def succeed(self) -> None:
        self._set_db(status=JobStatus.SUCCEEDED, progress=100.0, finished_at=datetime.now(UTC))
        self._publish({"event": "succeeded", "progress": 100.0})

    def fail(self, error: str) -> None:
        self._set_db(status=JobStatus.FAILED, error=error[:4000], finished_at=datetime.now(UTC))
        self._publish({"event": "failed", "error": error[:500]})

    # --------------------------------------------------------------- progress
    def update(self, stage: str, progress: float, message: str = "") -> None:
        """progress is 0-100 across the whole job."""
        progress = max(0.0, min(100.0, progress))
        now = time.monotonic()
        # DB at most every 2s or on >=1% jumps; Redis every call.
        if now - self._last_db_write > 2.0 or progress - self._last_progress >= 1.0:
            self._set_db(stage=stage, progress=progress)
            self._last_db_write = now
            self._last_progress = progress
        self._publish(
            {
                "event": "progress",
                "stage": stage,
                "progress": round(progress, 1),
                "message": message,
            }
        )

    def stage_scope(self, stage: str, base: float, span: float):
        """Adapter: pipeline ProgressCallback (0-1) → job progress (base..base+span)."""

        def callback(fraction: float, message: str) -> None:
            self.update(stage, base + span * max(0.0, min(1.0, fraction)), message)

        return callback

    # ---------------------------------------------------------------- helpers
    def _set_db(self, **fields: Any) -> None:
        with sync_session() as session:
            job = session.get(Job, self.job_id)
            if job is None:
                return
            for key, value in fields.items():
                setattr(job, key, value)

    def _publish(self, payload: dict[str, Any]) -> None:
        payload = {"job_id": str(self.job_id), "ts": time.time(), **payload}
        data = json.dumps(payload)
        try:
            self._redis.publish(job_channel(self.job_id), data)
            self._redis.publish(GLOBAL_CHANNEL, data)
        except redis_sync.RedisError:
            pass  # progress events are best-effort; DB state is authoritative
