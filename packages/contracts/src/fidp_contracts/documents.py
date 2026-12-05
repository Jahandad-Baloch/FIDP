# FILE: packages/contracts/src/fidp_contracts/documents.py
"""Queue-level contracts: one DocumentRecord per uploaded file."""

from datetime import datetime
from enum import StrEnum

from .common import ApiError, Confidence, Contract, JsonPointer
from .doctypes import DocumentType, DocumentTypeChoice
from .settings import LlmSelection


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    QUEUED = "queued"
    PROCESSING = "processing"
    NEEDS_REVIEW = "needs_review"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    EXPORTED = "exported"
    FAILED = "failed"
    CANCELLED = "cancelled"


S = DocumentStatus
ALLOWED_TRANSITIONS: dict[DocumentStatus, set[DocumentStatus]] = {
    S.UPLOADED: {S.QUEUED, S.CANCELLED},
    S.QUEUED: {S.PROCESSING, S.CANCELLED},
    S.PROCESSING: {
        S.NEEDS_REVIEW,
        S.APPROVED,
        S.FAILED,
        S.CANCELLED,
        S.QUEUED,
    },  # S.QUEUED enables retryable backoff
    S.NEEDS_REVIEW: {S.NEEDS_REVIEW, S.IN_REVIEW, S.QUEUED, S.APPROVED, S.CANCELLED},
    S.IN_REVIEW: {S.IN_REVIEW, S.NEEDS_REVIEW, S.APPROVED, S.QUEUED, S.CANCELLED},
    # Allow S.APPROVED -> S.APPROVED self-transitions when saving edits on approved documents
    S.APPROVED: {S.APPROVED, S.EXPORTED, S.IN_REVIEW, S.QUEUED},
    S.EXPORTED: {S.EXPORTED, S.IN_REVIEW, S.QUEUED},
    S.FAILED: {S.QUEUED},
    S.CANCELLED: {S.QUEUED},
}


class ProcessingMode(StrEnum):
    REALTIME = "realtime"
    BATCH = "batch"


def can_transition(src: DocumentStatus, dst: DocumentStatus) -> bool:
    # Self-transitions are valid operational updates (new version, pointer updates)
    if src == dst:
        return True
    return dst in ALLOWED_TRANSITIONS[src]


class DetectedType(Contract):
    type: DocumentType
    confidence: Confidence
    method: str = "heuristic"  # heuristic | llm | manual


class ReviewReason(StrEnum):
    LOW_CONFIDENCE = "low_confidence"
    UNLINKED = "unlinked"
    AMBIGUOUS = "ambiguous"
    FUZZY = "fuzzy"
    FAILED_CHECK = "failed_check"
    ALWAYS_REVIEW = "always_review"


class ReviewItem(Contract):
    pointer: JsonPointer
    node_id: str | None = None
    reasons: list[ReviewReason]


class ReviewSummary(Contract):
    pending: int = 0  # distinct items needing review
    low_confidence: int = 0
    ambiguous: int = 0
    fuzzy: int = 0
    unlinked: int = 0
    failed_checks: int = 0
    always_review: int = 0


class DocumentRecord(Contract):
    """Operational data only. What the document *says* lives in DocumentInfo (result)."""

    document_id: str
    user_id: str
    filename: str
    size_bytes: int
    sha256: str
    mime_type: str = "application/pdf"
    source_artifact_id: str | None = None
    batch_id: str | None = None
    priority: int = 0
    processing_mode: ProcessingMode = ProcessingMode.REALTIME
    llm: LlmSelection | None = None
    page_count: int | None = None
    requested_type: DocumentTypeChoice = "auto"
    detected_type: DetectedType | None = None
    status: DocumentStatus = DocumentStatus.UPLOADED
    current_run_id: str | None = None
    current_result_id: str | None = None
    current_result_version: int | None = None
    review_summary: ReviewSummary | None = None
    uploaded_at: datetime
    updated_at: datetime
    error: ApiError | None = None
    deleted_at: datetime | None = None  # soft delete

    @property
    def effective_type(self) -> DocumentType | None:
        if self.requested_type != "auto":
            return DocumentType(self.requested_type)
        return self.detected_type.type if self.detected_type else None
