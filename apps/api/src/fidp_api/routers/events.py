# apps/api/src/fidp_api/routers/events.py
"""Server-Sent Events (SSE) router for real-time queue and pipeline tracking."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import suppress

import psycopg
from fastapi import APIRouter, Depends, Header, Request
from fidp_contracts.common import utcnow
from fidp_contracts.pipeline.runs import HeartbeatEvent, SseEnvelope
from psycopg import sql
from sse_starlette.sse import EventSourceResponse

from ..dependencies import get_current_user_id
from ..settings import get_settings

router = APIRouter(tags=["events"])


def _get_pg_conninfo() -> str:
    settings = get_settings()
    return settings.database_url.replace("postgresql+psycopg://", "postgresql://").replace(
        "postgresql+asyncpg://", "postgresql://"
    )


async def global_event_generator(last_event_seq: int, request: Request) -> AsyncIterator[str]:
    """Streams system-wide workspace events (document status, results, queue changes)."""
    settings = get_settings()
    sequence = last_event_seq

    if "postgresql" in settings.database_url:
        conninfo = _get_pg_conninfo()
        async with (
            await psycopg.AsyncConnection.connect(conninfo, autocommit=True) as aconn,
            aconn.cursor() as cur,
        ):
            await cur.execute(sql.SQL("LISTEN fidp_global_events;"))
            await cur.execute(sql.SQL("LISTEN run_events;"))

            gen = aconn.notifies()
            while True:
                if await request.is_disconnected():
                    break
                try:
                    notify = await asyncio.wait_for(gen.__anext__(), timeout=15.0)
                    try:
                        payload = json.loads(notify.payload)
                    except (json.JSONDecodeError, TypeError):
                        continue

                    sequence += 1
                    envelope = SseEnvelope(
                        event_id=f"global_{sequence}",
                        sequence=sequence,
                        ts=utcnow(),
                        event=payload,
                    )
                    yield envelope.model_dump_json()
                except TimeoutError:
                    sequence += 1
                    heartbeat = SseEnvelope(
                        event_id=f"global_{sequence}",
                        sequence=sequence,
                        ts=utcnow(),
                        event=HeartbeatEvent(),
                    )
                    yield heartbeat.model_dump_json()
    else:
        # SQLite / in-process fallback
        while True:
            if await request.is_disconnected():
                break
            await asyncio.sleep(1.0)
            sequence += 1
            yield SseEnvelope(
                event_id=f"global_{sequence}",
                sequence=sequence,
                ts=utcnow(),
                event=HeartbeatEvent(),
            ).model_dump_json()


async def run_event_generator(
    run_id: str, last_event_seq: int, request: Request
) -> AsyncIterator[str]:
    """Streams run-specific execution events to the DAG graph visualizer."""
    settings = get_settings()
    sequence = last_event_seq
    run_channel = f"run_events_{run_id}"

    if "postgresql" in settings.database_url:
        conninfo = _get_pg_conninfo()
        async with (
            await psycopg.AsyncConnection.connect(conninfo, autocommit=True) as aconn,
            aconn.cursor() as cur,
        ):
            await cur.execute(sql.SQL("LISTEN {};").format(sql.Identifier(run_channel)))
            await cur.execute(sql.SQL("LISTEN run_events;"))

            gen = aconn.notifies()
            while True:
                if await request.is_disconnected():
                    break
                try:
                    notify = await asyncio.wait_for(gen.__anext__(), timeout=15.0)
                    try:
                        payload = json.loads(notify.payload)
                    except (json.JSONDecodeError, TypeError):
                        continue

                    # Filter: accept if arriving on dedicated channel or if payload references run_id
                    if notify.channel == run_channel or payload.get("run_id") == run_id:
                        sequence += 1
                        envelope = SseEnvelope(
                            event_id=f"{run_id}_{sequence}",
                            sequence=sequence,
                            ts=utcnow(),
                            event=payload,
                        )
                        yield envelope.model_dump_json()
                except TimeoutError:
                    sequence += 1
                    heartbeat = SseEnvelope(
                        event_id=f"{run_id}_{sequence}",
                        sequence=sequence,
                        ts=utcnow(),
                        event=HeartbeatEvent(),
                    )
                    yield heartbeat.model_dump_json()
    else:
        # SQLite fallback
        while True:
            if await request.is_disconnected():
                break
            await asyncio.sleep(0.5)
            sequence += 1
            yield SseEnvelope(
                event_id=f"{run_id}_{sequence}",
                sequence=sequence,
                ts=utcnow(),
                event=HeartbeatEvent(),
            ).model_dump_json()


# 1. Global Workspace Stream: used by DocumentQueueTable
@router.get("/api/v1/events")
@router.get("/api/v1/runs/events")  # Alias matching DocumentQueueTable.tsx
async def stream_global_events(
    request: Request,
    last_event_id: str | None = Header(None, alias="Last-Event-ID"),
    user_id: str = Depends(get_current_user_id),
) -> EventSourceResponse:
    start_seq = 0
    if last_event_id and "_" in last_event_id:
        with suppress(ValueError):
            start_seq = int(last_event_id.split("_")[-1])

    return EventSourceResponse(
        global_event_generator(start_seq, request),
        media_type="text/event-stream",
    )


# 2. Targeted Run Stream: used by PipelineGraphView
@router.get("/api/v1/runs/{run_id}/events")
async def stream_run_events(
    run_id: str,
    request: Request,
    last_event_id: str | None = Header(None, alias="Last-Event-ID"),
    user_id: str = Depends(get_current_user_id),
) -> EventSourceResponse:
    start_seq = 0
    if last_event_id and "_" in last_event_id:
        with suppress(ValueError):
            start_seq = int(last_event_id.split("_")[-1])

    return EventSourceResponse(
        run_event_generator(run_id, start_seq, request),
        media_type="text/event-stream",
    )
