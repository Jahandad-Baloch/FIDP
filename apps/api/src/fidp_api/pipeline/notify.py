# apps/api/src/fidp_api/pipeline/notify.py
"""PostgreSQL NOTIFY event publisher for real-time SSE stream delivery."""

from __future__ import annotations

import json
import logging

from fidp_contracts.pipeline.runs import (
    DocumentStatusEvent,
    NodeEvent,
    PipelineEvent,
    PipelineNodeState,
    ResultUpdatedEvent,
)
from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger("fidp_notify")


def _truncate_payload_if_oversized(event: PipelineEvent) -> PipelineEvent:
    """Strip verbose metadata if JSON payload approaches the PostgreSQL 8000-byte NOTIFY limit."""
    if isinstance(event, NodeEvent):
        return NodeEvent(
            run_id=event.run_id,
            document_id=event.document_id,
            node=PipelineNodeState(
                node_id=event.node.node_id,
                kind=event.node.kind,
                status=event.node.status,
                attempt=event.node.attempt,
            ),
        )
    return event


def publish_event(
    session: Session,
    event: PipelineEvent,
    run_id: str | None = None,
) -> None:
    """Broadcasts a PipelineEvent to targeted PostgreSQL NOTIFY channels."""
    payload = json.dumps(event.model_dump(mode="json"))

    # PostgreSQL NOTIFY max payload is 8000 bytes; keeping under 7500 for safety margin
    if len(payload.encode("utf-8")) > 7500:
        lean_event = _truncate_payload_if_oversized(event)
        payload = json.dumps(lean_event.model_dump(mode="json"))

    if session.bind and session.bind.dialect.name == "postgresql":
        escaped = payload.replace("'", "''")
        target_run_id = run_id or getattr(event, "run_id", None)

        if isinstance(event, (DocumentStatusEvent, ResultUpdatedEvent)):
            session.execute(text(f"NOTIFY fidp_global_events, '{escaped}';"))
        elif target_run_id:
            # Broadcast to specific channel AND shared demux channel
            session.execute(text(f"NOTIFY run_events_{target_run_id}, '{escaped}';"))
            session.execute(text(f"NOTIFY fidp_run_events, '{escaped}';"))
        else:
            session.execute(text(f"NOTIFY fidp_global_events, '{escaped}';"))
