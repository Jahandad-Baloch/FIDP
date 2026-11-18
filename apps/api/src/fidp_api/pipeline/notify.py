# apps/api/src/fidp_api/pipeline/notify.py
"""PostgreSQL NOTIFY event publisher for real-time SSE stream delivery."""

from __future__ import annotations

import json
import logging

from fidp_contracts.pipeline.runs import (
    DocumentStatusEvent,
    HeartbeatEvent,
    NodeEvent,
    PipelineEvent,
    PipelineNodeState,
    ResultUpdatedEvent,
)
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..db.models import DocumentRow

logger = logging.getLogger("fidp_notify")


def _truncate_payload_if_oversized(event: PipelineEvent) -> PipelineEvent:
    """Strip verbose metadata if JSON payload approaches the PostgreSQL 8000-byte NOTIFY limit."""
    if isinstance(event, NodeEvent):
        return NodeEvent(
            run_id=event.run_id,
            document_id=event.document_id,
            user_id=event.user_id,
            org_id=event.org_id,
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
    if not isinstance(event, HeartbeatEvent) and event.user_id is None:
        doc_id = getattr(event, "document_id", None)
        if doc_id:
            owner = session.execute(
                select(DocumentRow.user_id, DocumentRow.org_id).where(
                    DocumentRow.document_id == doc_id
                )
            ).first()
            if owner:
                event = event.model_copy(update={"user_id": owner[0], "org_id": owner[1]})

    payload = json.dumps(event.model_dump(mode="json"))

    if len(payload.encode("utf-8")) > 7500:
        lean_event = _truncate_payload_if_oversized(event)
        payload = json.dumps(lean_event.model_dump(mode="json"))

    if session.bind and session.bind.dialect.name == "postgresql":
        escaped = payload.replace("'", "''")
        target_run_id = run_id or getattr(event, "run_id", None)

        if isinstance(event, (DocumentStatusEvent, ResultUpdatedEvent)):
            session.execute(text(f"NOTIFY fidp_global_events, '{escaped}';"))
        elif target_run_id:
            session.execute(text(f"NOTIFY run_events_{target_run_id}, '{escaped}';"))
            session.execute(text(f"NOTIFY fidp_run_events, '{escaped}';"))
        else:
            session.execute(text(f"NOTIFY fidp_global_events, '{escaped}';"))
