# FILE: packages/contracts/src/fidp_contracts/pipeline/kinds.py
"""Execution status and node taxonomy for the processing graph."""

from enum import StrEnum


class NodeKind(StrEnum):
    INGEST = "ingest"
    GEOMETRY = "geometry"
    CLASSIFY = "classify"
    EXTRACT = "extract"
    ALIGN = "align"
    VALIDATE = "validate"
    HITL_GATE = "hitl_gate"
    EXPORT = "export"


class NodeStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    WAITING_HUMAN = "waiting_human"
