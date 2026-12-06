# apps/api/src/fidp_api/routers/events.py
"""Server-Sent Events (SSE) router with connection-pooled event broadcasting."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import suppress
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fidp_contracts.common import utcnow
from fidp_contracts.pipeline.runs import HeartbeatEvent, PipelineEvent, SseEnvelope
from fidp_contracts.views import TokenClaims
from psycopg import sql
from pydantic import TypeAdapter
from sqlalchemy import select
from sse_starlette.sse import EventSourceResponse

from ..db import SessionLocal
from ..db.models import DocumentRow, RunRow
from ..dependencies import (
    get_current_user_claims,
    get_tenant_scope,
    resolve_user_profile,
    tenant_filter,
)

logger = logging.getLogger("fidp_events")
router = APIRouter(tags=["events"])

_PIPELINE_EVENT_ADAPTER: TypeAdapter[PipelineEvent] = TypeAdapter(PipelineEvent)


class EventBroadcaster:
    """Maintains a single shared listener connection and demultiplexes events to in-memory subscriber queues."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._task: asyncio.Task[None] | None = None
        self._running = False

    def start(self, database_url: str) -> None:
        if self._task is None and "postgresql" in database_url:
            self._running = True
            self._task = asyncio.create_task(self._listener_loop(database_url))

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)

    def broadcast_local(self, payload: dict[str, Any]) -> None:
        """In-process broadcast fallback for local SQLite development or mock tests."""
        for q in list(self._subscribers):
            with suppress(asyncio.QueueFull):
                q.put_nowait(payload)

    async def _listener_loop(self, database_url: str) -> None:
        conninfo = database_url.replace("postgresql+psycopg://", "postgresql://").replace(
            "postgresql+asyncpg://", "postgresql://"
        )

        while self._running:
            try:
                async with (
                    await psycopg.AsyncConnection.connect(conninfo, autocommit=True) as aconn,
                    aconn.cursor() as cur,
                ):
                    await cur.execute(sql.SQL("LISTEN fidp_global_events;"))
                    await cur.execute(sql.SQL("LISTEN fidp_run_events;"))
                    logger.info("Shared SSE Postgres listener connection initialized.")

                    async for notify in aconn.notifies():
                        if not self._running:
                            break
                        try:
                            payload = json.loads(notify.payload)
                            channel = notify.channel
                            payload["_channel"] = channel
                            for q in list(self._subscribers):
                                with suppress(asyncio.QueueFull):
                                    q.put_nowait(payload)
                        except Exception as exc:
                            logger.debug(f"Failed to decode broadcast notification: {exc}")

            except (asyncio.CancelledError, GeneratorExit):
                break
            except Exception as exc:
                logger.warning(f"Shared SSE listener disconnected ({exc}). Reconnecting in 3s...")
                await asyncio.sleep(3.0)


broadcaster = EventBroadcaster()


def _is_event_for_subscriber(event: PipelineEvent, user_id: str, org_id: str | None) -> bool:
    if isinstance(event, HeartbeatEvent):
        return True
    if org_id is not None:
        return event.org_id == org_id
    return event.user_id == user_id and event.org_id is None


async def global_event_generator(
    last_event_seq: int,
    request: Request,
    subscriber_user_id: str,
    subscriber_org_id: str | None,
) -> AsyncIterator[str]:
    sequence = last_event_seq
    q = broadcaster.subscribe()

    try:
        while True:
            if await request.is_disconnected():
                break
            try:
                payload = await asyncio.wait_for(q.get(), timeout=15.0)
                try:
                    raw_payload = payload
                    if isinstance(raw_payload, dict) and "_channel" in raw_payload:
                        raw_payload = {k: v for k, v in raw_payload.items() if k != "_channel"}

                    event_model: PipelineEvent = _PIPELINE_EVENT_ADAPTER.validate_python(
                        raw_payload
                    )
                except Exception:
                    continue

                if not _is_event_for_subscriber(event_model, subscriber_user_id, subscriber_org_id):
                    continue

                sequence += 1
                envelope = SseEnvelope(
                    event_id=f"global_{sequence}",
                    sequence=sequence,
                    ts=utcnow(),
                    event=event_model,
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
    finally:
        broadcaster.unsubscribe(q)


async def run_event_generator(
    run_id: str,
    last_event_seq: int,
    request: Request,
    subscriber_user_id: str,
    subscriber_org_id: str | None,
) -> AsyncIterator[str]:
    sequence = last_event_seq
    q = broadcaster.subscribe()

    try:
        while True:
            if await request.is_disconnected():
                break
            try:
                payload = await asyncio.wait_for(q.get(), timeout=15.0)
                is_match = (
                    payload.get("run_id") == run_id
                    or payload.get("node", {}).get("run_id") == run_id
                    or payload.get("_channel") == f"run_events_{run_id}"
                )
                if not is_match:
                    continue

                try:
                    raw_payload = payload
                    if isinstance(raw_payload, dict) and "_channel" in raw_payload:
                        raw_payload = {k: v for k, v in raw_payload.items() if k != "_channel"}

                    event_model: PipelineEvent = _PIPELINE_EVENT_ADAPTER.validate_python(
                        raw_payload
                    )
                except Exception:
                    continue

                if not _is_event_for_subscriber(event_model, subscriber_user_id, subscriber_org_id):
                    continue

                sequence += 1
                envelope = SseEnvelope(
                    event_id=f"{run_id}_{sequence}",
                    sequence=sequence,
                    ts=utcnow(),
                    event=event_model,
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
    finally:
        broadcaster.unsubscribe(q)


@router.get("/api/v1/events")
@router.get("/api/v1/runs/events")
async def stream_global_events(
    request: Request,
    claims: Annotated[TokenClaims | None, Depends(get_current_user_claims)] = None,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> EventSourceResponse:
    with SessionLocal() as db:
        profile = resolve_user_profile(db, claims)
        user_id, org_id = get_tenant_scope(profile)

    start_seq = 0
    if last_event_id and "_" in last_event_id:
        with suppress(ValueError):
            start_seq = int(last_event_id.split("_")[-1])

    return EventSourceResponse(
        global_event_generator(start_seq, request, user_id, org_id),
        media_type="text/event-stream",
    )


@router.get("/api/v1/runs/{run_id}/events")
async def stream_run_events(
    run_id: str,
    request: Request,
    claims: Annotated[TokenClaims | None, Depends(get_current_user_claims)] = None,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> EventSourceResponse:
    with SessionLocal() as db:
        profile = resolve_user_profile(db, claims)
        user_id, org_id = get_tenant_scope(profile)
        run_row = db.execute(select(RunRow).where(RunRow.run_id == run_id)).scalars().first()
        if not run_row:
            raise HTTPException(status_code=404, detail="Run not found.")
        doc = (
            db.execute(
                select(DocumentRow.document_id).where(
                    DocumentRow.document_id == run_row.document_id,
                    tenant_filter(DocumentRow, user_id, org_id),
                    DocumentRow.deleted_at.is_(None),
                )
            )
            .scalars()
            .first()
        )
        if not doc:
            raise HTTPException(status_code=404, detail="Run not found.")

    start_seq = 0
    if last_event_id and "_" in last_event_id:
        with suppress(ValueError):
            start_seq = int(last_event_id.split("_")[-1])

    return EventSourceResponse(
        run_event_generator(run_id, start_seq, request, user_id, org_id),
        media_type="text/event-stream",
    )
