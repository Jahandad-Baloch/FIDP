# FILE: packages/contracts/src/fidp_contracts/pipeline/state.py
"""LangGraph graph state, typed node outputs, and HITL decision handshakes."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field, model_validator

from ..alignment import AlignmentReport
from ..common import ApiError, Confidence, Contract, JsonPointer, NodeId
from ..documents import DetectedType, ReviewSummary
from ..llm import LlmCallRecord
from ..provenance import ProvenanceMap
from ..results import ValidationReport
from ..settings import LlmSelection
from .runs import RunConfigSnapshot


class ClassifyOutput(Contract):
    detected: DetectedType
    signals: dict[str, float] = {}  # e.g. keyword hit scores per type


class GeometryOutput(Contract):
    layout_artifact_id: str
    page_count: int
    word_count: int
    table_rows: int
    checks: dict[str, Any] = {}


class ExtractOutput(Contract):
    llm_call: LlmCallRecord
    extraction: dict[str, Any]
    evidence: dict[JsonPointer, list[str]] = {}
    self_confidence: dict[JsonPointer, Confidence] = {}
    schema_valid: bool = True
    repair_attempts: int = 0


class AlignOutput(Contract):
    provenance: ProvenanceMap
    node_ids: dict[JsonPointer, NodeId]
    report: AlignmentReport


class ValidateOutput(Contract):
    report: ValidationReport
    review_summary: ReviewSummary


class HitlInterrupt(Contract):
    """Emitted by the hitl_gate node when it pauses the graph."""

    run_id: str
    document_id: str
    result_id: str
    version: int
    review_summary: ReviewSummary
    reasons: list[str] = []
    created_at: datetime


class HitlAction(StrEnum):
    APPROVE = "approve"
    EDIT_AND_APPROVE = "edit_and_approve"
    RERUN = "rerun"
    REJECT = "reject"


class HitlDecision(Contract):
    """The resume value for the interrupted graph."""

    action: HitlAction
    user_id: str
    result_version: int | None = None  # required when edits were saved
    rerun_llm: LlmSelection | None = None
    comment: str | None = None
    decided_at: datetime | None = None

    @model_validator(mode="after")
    def _rules(self) -> "HitlDecision":
        if self.action == HitlAction.EDIT_AND_APPROVE and self.result_version is None:
            raise ValueError("edit_and_approve requires result_version")
        if self.action == HitlAction.REJECT and not (self.comment or "").strip():
            raise ValueError("reject requires a comment")
        if self.action != HitlAction.RERUN and self.rerun_llm is not None:
            raise ValueError("rerun_llm is only valid for action=rerun")
        return self


class PipelineState(Contract):
    """Graph state. Each node reads earlier outputs and writes exactly its own field."""

    run_id: str
    document_id: str
    user_id: str
    org_id: str | None = None
    config: RunConfigSnapshot
    source_artifact_id: str | None = None
    classify: ClassifyOutput | None = None
    geometry: GeometryOutput | None = None
    extract: ExtractOutput | None = None
    align: AlignOutput | None = None
    validate_: ValidateOutput | None = Field(default=None, alias="validate")
    result_id: str | None = None
    hitl: HitlInterrupt | None = None
    decision: HitlDecision | None = None
    error: ApiError | None = None
