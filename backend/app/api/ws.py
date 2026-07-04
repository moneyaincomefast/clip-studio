"""WebSocket progress: bridges Redis pub/sub events to the dashboard."""

from __future__ import annotations

import contextlib

import redis.asyncio as aioredis
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import get_settings
from app.core.logging import get_logger
from app.services.progress import GLOBAL_CHANNEL, job_channel

logger = get_logger(__name__)

router = APIRouter(tags=["ws"])


async def _stream(websocket: WebSocket, channel: str) -> None:
    await websocket.accept()
    client = aioredis.from_url(get_settings().redis_url)
    pubsub = client.pubsub()
    await pubsub.subscribe(channel)
    try:
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15.0)
            if message is not None:
                await websocket.send_text(message["data"].decode())
            else:
                # Keepalive; also surfaces disconnects promptly.
                await websocket.send_text('{"event":"ping"}')
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        with contextlib.suppress(Exception):
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()
            await client.aclose()


@router.websocket("/ws/jobs")
async def ws_all_jobs(websocket: WebSocket) -> None:
    await _stream(websocket, GLOBAL_CHANNEL)


@router.websocket("/ws/jobs/{job_id}")
async def ws_job(websocket: WebSocket, job_id: str) -> None:
    await _stream(websocket, job_channel(job_id))
