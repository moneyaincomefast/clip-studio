"""Celery application.

Two queues protect the 16 GB machine:
- `ml`    — model inference (Whisper, LLM, …). Concurrency 1: never load two
            multi-GB models at once.
- `media` — ffmpeg/IO-bound work. Concurrency 2.

Workers are started per-queue by start.sh / the Makefile.
"""

from __future__ import annotations

from celery import Celery

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "clipstudio",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_default_queue="media",
    task_routes={
        "app.workers.tasks.ml.*": {"queue": "ml"},
        "app.workers.tasks.media.*": {"queue": "media"},
    },
    # acks_late would redeliver a task whose worker crashed — for multi-hour
    # ML pipelines that means surprise re-runs hogging the solo worker.
    # Ack on receipt instead; a crashed job simply stays failed in the DB.
    task_acks_late=False,
    worker_prefetch_multiplier=1,  # long tasks: don't hoard work in one worker
    task_track_started=True,
    result_expires=7 * 24 * 3600,
    broker_connection_retry_on_startup=True,
    timezone="UTC",
)
