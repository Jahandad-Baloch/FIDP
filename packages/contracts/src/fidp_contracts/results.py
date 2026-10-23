# FILE: packages/contracts/src/fidp_contracts/results.py
"""Extraction result envelope: generalizes BankStatementResult to any document type."""

from datetime import date, datetime
from enum import StrEnum
from typing import Generic, TypeVar

from pydantic import BaseModel, model_validator

from .common import Confidence, Contract, CurrencyCode, JsonPointer, NodeId
from .doctypes import DocumentType
from .provenance import ProvenanceMap

DocTypeT = TypeVar("DocTypeT", bound=DocumentType, default=DocumentType)
PayloadT = TypeVar("PayloadT", bound=BaseModel)


class DocumentInfo(Contract):
    """What the document says about itself (not operational file metadata; see DocumentRecord)."""

    page_count: int | None = None
    issuer: str | None = None  # bank / vendor name
    currency: CurrencyCode | None = None
    language: str | None = None
    document_date: date | None = None
    identifiers: dict[str, str] = {}  # e.g. {"account_mask": "***6885"}


class FieldSource(StrEnum):
    LLM = "llm"
    DERIVED = "derived"
    MANUAL = "manual"


class ReviewState(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    EDITED = "edited"
    REJECTED = "rejected"


class FieldMeta(Contract):
    node_id: NodeId
    confidence: Confidence | None = None  # model-reported or calibrated; may be absent
    source: FieldSource = FieldSource.LLM
    review_state: ReviewState = ReviewState.PENDING
    confidence_components: dict[str, float] = {}  # e.g. {"alignment": 0.97}


class CorrectionOp(StrEnum):
    REPLACE = "replace"
    ADD = "add"
    REMOVE = "remove"
    MOVE = "move"


class Correction(Contract):
    """Append-only audit record of one human edit."""

    id: str
    pointer: JsonPointer
    node_id: NodeId
    op: CorrectionOp
    old: object | None = None
    new: object | None = None
    user_id: str
    at: datetime
    reason: str | None = None


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class CheckStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ValidationCheck(Contract):
    id: str  # e.g. "balance_chain"
    severity: Severity = Severity.ERROR
    status: CheckStatus
    message: str
    pointers: list[JsonPointer] = []
    expected: str | None = None
    actual: str | None = None


class ValidationReport(Contract):
    checks: list[ValidationCheck] = []

    @property
    def failed(self) -> list[ValidationCheck]:
        return [c for c in self.checks if c.status == CheckStatus.FAILED]

    @property
    def passed(self) -> bool:
        return not any(c.severity == Severity.ERROR for c in self.failed)


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Approval(Contract):
    status: ApprovalStatus = ApprovalStatus.PENDING
    by: str | None = None
    at: datetime | None = None


class ExtractionResult(Contract, Generic[PayloadT, DocTypeT]):
    result_id: str
    document_id: str
    run_id: str
    version: int  # optimistic-concurrency token
    parent_version: int | None = None
    document_type: DocTypeT
    schema_version: str
    created_at: datetime
    created_by: str  # user_id or "system"

    document_info: DocumentInfo
    extraction: PayloadT
    validation: ValidationReport = ValidationReport()

    field_meta: dict[JsonPointer, FieldMeta] = {}
    node_ids: dict[JsonPointer, NodeId] = {}
    provenance: ProvenanceMap = ProvenanceMap()
    corrections: list[Correction] = []
    approval: Approval = Approval()

    @model_validator(mode="after")
    def _ids_consistent(self):
        """node_id for a pointer must agree across node_ids, field_meta and provenance."""
        for ptr, meta in self.field_meta.items():
            nid = self.node_ids.get(ptr)
            if nid is not None and nid != meta.node_id:
                raise ValueError(
                    f"node_id mismatch for {ptr!r}: node_ids={nid} field_meta={meta.node_id}"
                )
        for ptr, link in self.provenance.links.items():
            nid = self.node_ids.get(ptr)
            if nid is not None and nid != link.node_id:
                raise ValueError(
                    f"node_id mismatch for {ptr!r}: node_ids={nid} provenance={link.node_id}"
                )
        if self.version < 1:
            raise ValueError("version must be >= 1")
        return self
