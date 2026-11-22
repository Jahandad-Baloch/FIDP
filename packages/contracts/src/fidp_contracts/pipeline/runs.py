# FILE: packages/contracts/src/fidp_contracts/pipeline/runs.py
"""Runtime pipeline run execution snapshots, node states, and SSE event streaming."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from fidp_contracts.documents import DocumentStatus

from ..common import ApiError, Contract
from ..doctypes.base import DocumentType
from ..settings import HitlPolicy, LlmSelection, PrivacyPolicy
from .kinds import NodeKind, NodeStatus


class RunConfigSnapshot(Contract):
    """Frozen at run start so later settings changes never rewrite history."""

    document_type: DocumentType
    schema_version: str
    pipeline_id: str
    llm: LlmSelection
    hitl: HitlPolicy
    privacy: PrivacyPolicy = PrivacyPolicy()
    prompt_version: str | None = None
    geometry_params: dict[str, float | int | str] = {}


class NodeMetrics(Contract):
    latency_ms: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None


class PipelineNodeState(Contract):
    node_id: str
    kind: NodeKind
    status: NodeStatus = NodeStatus.PENDING
    attempt: int = 1
    started_at: datetime | None = None
    ended_at: datetime | None = None
    metrics: NodeMetrics | None = None
    error: ApiError | None = None
    artifact_refs: list[str] = []
    trace_id: str | None = None  # OpenTelemetry


class PipelineRun(Contract):
    run_id: str
    document_id: str
    config: RunConfigSnapshot
    status: NodeStatus = NodeStatus.PENDING
    nodes: list[PipelineNodeState] = []
    started_at: datetime | None = None
    finished_at: datetime | None = None
    parent_run_id: str | None = None  # re-run lineage
    triggered_by: str = "system"  # user_id, "system" or "retry"
    trace_id: str | None = None
    error: ApiError | None = None  # summary of the failing node's error


# ---- SSE events (server -> client)
class RunStatusEvent(Contract):
    type: Literal["run_status"] = "run_status"
    run_id: str
    document_id: str
    status: NodeStatus
    user_id: str | None = None
    org_id: str | None = None


class NodeEvent(Contract):
    type: Literal["node_update"] = "node_update"
    run_id: str
    document_id: str
    node: PipelineNodeState
    user_id: str | None = None
    org_id: str | None = None


class DocumentStatusEvent(Contract):
    type: Literal["document_status"] = "document_status"
    document_id: str
    status: DocumentStatus
    user_id: str | None = None
    org_id: str | None = None


class ResultUpdatedEvent(Contract):
    type: Literal["result_updated"] = "result_updated"
    document_id: str
    result_id: str
    version: int
    user_id: str | None = None
    org_id: str | None = None


class ArtifactReadyEvent(Contract):
    type: Literal["artifact_ready"] = "artifact_ready"
    document_id: str
    artifact_id: str
    kind: str
    user_id: str | None = None
    org_id: str | None = None


class HeartbeatEvent(Contract):
    type: Literal["heartbeat"] = "heartbeat"


PipelineEvent = Annotated[
    RunStatusEvent
    | NodeEvent
    | DocumentStatusEvent
    | ResultUpdatedEvent
    | ArtifactReadyEvent
    | HeartbeatEvent,
    Field(discriminator="type"),
]


class SseEnvelope(Contract):
    """One SSE message. `event_id`/`sequence` let clients resume via Last-Event-ID."""

    event_id: str
    sequence: int
    ts: datetime
    event: PipelineEvent
