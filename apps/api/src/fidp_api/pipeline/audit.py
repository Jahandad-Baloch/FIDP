# File: apps/api/src/fidp_api/pipeline/audit.py
"""Audit decorator for pipeline nodes: persists node states and broadcasts SSE events."""

import functools
import json
import time
from collections.abc import Callable
from typing import Any

from fidp_api.db.models import RunNodeRow
from fidp_api.pipeline.context import get_pipeline_context
from fidp_contracts.common import ApiError, utcnow
from fidp_contracts.errors import error_from_exception
from fidp_contracts.pipeline.kinds import NodeKind, NodeStatus
from fidp_contracts.pipeline.runs import NodeEvent, NodeMetrics, PipelineNodeState
from fidp_contracts.pipeline.state import PipelineState
from sqlalchemy import select, text


def audit_node(kind: NodeKind, node_id: str) -> Callable:
    """Wraps a LangGraph node function with timing, persistence, and PostgreSQL NOTIFY."""

    def decorator(
        func: Callable[[PipelineState], PipelineState],
    ) -> Callable[[PipelineState], PipelineState]:
        @functools.wraps(func)
        def wrapper(state: PipelineState) -> PipelineState:
            ctx = get_pipeline_context()
            s = ctx.session
            t0 = time.perf_counter()
            start_ts = utcnow()

            # 1. Fetch or create RunNodeRow
            row = (
                s.execute(
                    select(RunNodeRow).where(
                        RunNodeRow.run_id == state.run_id,
                        RunNodeRow.node_id == node_id,
                    )
                )
                .scalars()
                .first()
            )

            if not row:
                row = RunNodeRow(
                    run_id=state.run_id,
                    node_id=node_id,
                    kind=kind.value,
                    status=NodeStatus.RUNNING.value,
                    attempt=1,
                    started_at=start_ts,
                    artifact_refs=[],
                )
                s.add(row)
            else:
                row.status = NodeStatus.RUNNING.value
                row.started_at = start_ts
                row.attempt += 1

            s.flush()
            _notify_node_event(s, state, row)
            s.commit()

            # 2. Execute node logic
            try:
                new_state = func(state)
                latency_ms = int((time.perf_counter() - t0) * 1000)
                end_ts = utcnow()

                row.status = (
                    NodeStatus.WAITING_HUMAN.value
                    if new_state.hitl and kind == NodeKind.HITL_GATE
                    else NodeStatus.SUCCEEDED.value
                )
                row.ended_at = end_ts
                row.metrics = {"latency_ms": latency_ms}
                s.flush()
                _notify_node_event(s, new_state, row)
                s.commit()
                return new_state

            except Exception as exc:
                latency_ms = int((time.perf_counter() - t0) * 1000)
                end_ts = utcnow()

                # Type-safe conversion to ApiError contract
                err = error_from_exception(exc)

                row.status = NodeStatus.FAILED.value
                row.ended_at = end_ts
                row.metrics = {"latency_ms": latency_ms}
                row.error = err.model_dump(mode="json")
                s.flush()
                _notify_node_event(s, state, row)
                s.commit()

                # Record error in state and re-raise so LangGraph interrupts execution
                state.error = err
                raise exc

        return wrapper

    return decorator


def _notify_node_event(s: Any, state: PipelineState, row: RunNodeRow) -> None:
    """Emits Postgres NOTIFY run_events with serialized NodeEvent payload."""
    metrics_obj = NodeMetrics(**row.metrics) if row.metrics else None
    error_obj = ApiError(**row.error) if row.error else None

    node_state = PipelineNodeState(
        node_id=row.node_id,
        kind=NodeKind(row.kind),
        status=NodeStatus(row.status),
        attempt=row.attempt,
        started_at=row.started_at,
        ended_at=row.ended_at,
        metrics=metrics_obj,
        error=error_obj,
        artifact_refs=row.artifact_refs,
    )
    event = NodeEvent(
        run_id=state.run_id,
        document_id=state.document_id,
        node=node_state,
    )
    payload = json.dumps(event.model_dump(mode="json"))
    # Strip large fields or truncate if payload exceeds 7500 bytes
    if len(payload.encode("utf-8")) > 7500:
        event_lean = NodeEvent(
            run_id=state.run_id,
            document_id=state.document_id,
            node=PipelineNodeState(
                node_id=row.node_id,
                kind=NodeKind(row.kind),
                status=NodeStatus(row.status),
                attempt=row.attempt,
            ),
        )
        payload = json.dumps(event_lean.model_dump(mode="json"))
    # Only fire NOTIFY if connected to a PostgreSQL dialect
    if s.bind and s.bind.dialect.name == "postgresql":
        escaped = payload.replace("'", "''")
        s.execute(text(f"NOTIFY run_events, '{escaped}';"))
