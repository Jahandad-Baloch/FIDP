# File: apps/api/src/fidp_api/pipeline/audit.py
"""Audit decorator for pipeline nodes: persists node states and broadcasts SSE events."""

import functools
import json
import time
from collections.abc import Callable
from contextlib import suppress
from typing import Any, Protocol

from fidp_api.db.models import RunNodeRow
from fidp_api.pipeline.context import bind_pipeline_context, get_pipeline_context
from fidp_contracts.common import ApiError, utcnow
from fidp_contracts.errors import error_from_exception
from fidp_contracts.llm import TRACING_ATTR_DOCUMENT_ID, TRACING_ATTR_NODE_ID, TRACING_ATTR_RUN_ID
from fidp_contracts.pipeline.kinds import NodeKind, NodeStatus
from fidp_contracts.pipeline.runs import NodeEvent, NodeMetrics, PipelineNodeState
from fidp_contracts.pipeline.state import PipelineState
from sqlalchemy import select, text

from ..tracing import get_current_trace_id, start_span


class PipelineNode(Protocol):
    def __call__(self, state: PipelineState) -> PipelineState: ...


def audit_node(kind: NodeKind, node_id: str) -> Callable[[PipelineNode], PipelineNode]:
    """Wraps a LangGraph node function with timing, persistence, and PostgreSQL NOTIFY."""

    def decorator(func: PipelineNode) -> PipelineNode:
        @functools.wraps(func)
        def wrapper(state: PipelineState) -> PipelineState:
            bind_pipeline_context(state.run_id)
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

            current_trace = get_current_trace_id()
            if not row:
                row = RunNodeRow(
                    run_id=state.run_id,
                    node_id=node_id,
                    kind=kind.value,
                    status=NodeStatus.RUNNING.value,
                    attempt=1,
                    started_at=start_ts,
                    artifact_refs=[],
                    trace_id=current_trace,
                )
                s.add(row)
            else:
                row.status = NodeStatus.RUNNING.value
                row.started_at = start_ts
                row.attempt += 1
                row.trace_id = current_trace

            s.flush()
            _notify_node_event(s, state, row)
            s.commit()

            # 2. Execute node logic
            try:
                with start_span(
                    f"pipeline.node.{kind.value}",
                    {
                        TRACING_ATTR_DOCUMENT_ID: state.document_id,
                        TRACING_ATTR_RUN_ID: state.run_id,
                        TRACING_ATTR_NODE_ID: node_id,
                    },
                ):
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
                err = error_from_exception(exc)

                # Roll back the aborted transaction so we can write the failure state
                with suppress(Exception):
                    s.rollback()

                # Re-fetch or update the node row in a clean transaction
                try:
                    node_row = (
                        s.execute(
                            select(RunNodeRow).where(
                                RunNodeRow.run_id == state.run_id,
                                RunNodeRow.node_id == node_id,
                            )
                        )
                        .scalars()
                        .first()
                    )
                    if node_row:
                        node_row.status = NodeStatus.FAILED.value
                        node_row.ended_at = end_ts
                        node_row.metrics = {"latency_ms": latency_ms}
                        node_row.error = err.model_dump(mode="json")
                        s.flush()
                        _notify_node_event(s, state, node_row)
                        s.commit()
                except Exception as audit_err:
                    err = error_from_exception(audit_err)
                    s.rollback()

                state.error = err
                raise exc

        return wrapper

    return decorator


def _notify_node_event(s: Any, state: PipelineState, row: RunNodeRow) -> None:
    """Emits Postgres NOTIFY on run_events_{run_id} channel with serialized NodeEvent payload."""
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
        user_id=state.user_id,
        org_id=state.org_id,
        node=node_state,
    )
    payload = json.dumps(event.model_dump(mode="json"))
    if len(payload.encode("utf-8")) > 7500:
        event_lean = NodeEvent(
            run_id=state.run_id,
            document_id=state.document_id,
            user_id=state.user_id,
            org_id=state.org_id,
            node=PipelineNodeState(
                node_id=row.node_id,
                kind=NodeKind(row.kind),
                status=NodeStatus(row.status),
                attempt=row.attempt,
            ),
        )
        payload = json.dumps(event_lean.model_dump(mode="json"))

    # Broadcast directly to run_events_{state.run_id} to match listeners in events.py
    if s.bind and s.bind.dialect.name == "postgresql":
        escaped = payload.replace("'", "''")
        target_channel = f"run_events_{state.run_id}"
        s.execute(text(f"NOTIFY {target_channel}, '{escaped}';"))
        # Also broadcast to the shared demux channel the SSE broadcaster LISTENs on.
        s.execute(text(f"NOTIFY fidp_run_events, '{escaped}';"))
