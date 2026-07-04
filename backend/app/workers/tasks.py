"""Celery task definitions.

`ml.*` tasks run on the ml queue (concurrency 1, model-heavy);
`media.*` tasks run on the media queue (ffmpeg/IO, concurrency 2).
"""

from __future__ import annotations

import uuid

from app.workers.celery_app import celery_app


@celery_app.task(name="app.workers.tasks.media.ping")
def ping() -> str:
    """Trivial task used by tests and the doctor CLI to verify the queue works."""
    return "pong"


@celery_app.task(name="app.workers.tasks.ml.process_source", bind=True)
def process_source(self, job_id: str, source_video_id: str, params: dict | None = None) -> str:
    """The Process button: full pipeline for one source video."""
    from app.pipeline.orchestrator import PipelineRunner

    PipelineRunner(uuid.UUID(job_id), uuid.UUID(source_video_id), params or {}).run()
    return "done"


@celery_app.task(name="app.workers.tasks.media.rerender_clip", bind=True)
def rerender_clip(self, job_id: str, clip_id: str, params: dict | None = None) -> str:
    """Re-render one clip with new options (theme, toggles, trims) from cached
    artifacts — no ML work, so it runs on the media queue."""
    from app.services.rerender import run_rerender

    run_rerender(uuid.UUID(job_id), uuid.UUID(clip_id), params or {})
    return "done"


@celery_app.task(name="app.workers.tasks.ml.translate_clip", bind=True)
def translate_clip(self, job_id: str, clip_id: str, language: str, dub: bool = False) -> str:
    """Translated caption track (and optional offline dub) for a clip."""
    from app.services.translate import run_translation

    run_translation(uuid.UUID(job_id), uuid.UUID(clip_id), language, dub)
    return "done"
