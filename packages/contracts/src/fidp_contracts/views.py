# FILE: packages/contracts/src/fidp_contracts/views.py
"""Frontend-facing read/request models: bootstrap,
queue list, document detail, auth, layout slices."""

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, SecretStr

from .artifacts import Artifact
from .audit import AuditEvent
from .catalog import ModelCatalogEntry, PipelineDefinition
from .common import ApiError, Contract, JsonPointer, NodeId
from .doctypes.base import DocumentType, DocumentTypeDescriptor
from .documents import DocumentRecord, DocumentStatus, ReviewSummary
from .layout import KeyValue, LayoutLine, LayoutPage, LayoutSegment, LayoutWord, Table
from .llm import UsageSummary
from .pipeline.kinds import NodeKind, NodeStatus
from .pipeline.runs import PipelineNodeState
from .provenance import ProvenanceMap
from .results import Approval, Correction, FieldMeta
from .settings import LlmSelection, ProviderCredentialView, Role, UserProfile, UserSettings


# ---- dashboard models ----
class StatusCount(Contract):
    status: DocumentStatus
    count: int


class StageLatencyStat(Contract):
    kind: NodeKind
    median_ms: float
    p95_ms: float


class CorrectionHotspot(Contract):
    pointer_pattern: str
    edits: int


class DashboardSummary(Contract):
    total_documents: int
    processed_24h: int
    stp_rate: float
    pending_review_count: int
    failed_count: int
    queue_depth: int
    worker_heartbeat_age_s: float | None = None
    status_counts: list[StatusCount] = []
    attention_documents: list[DocumentRecord] = []
    stage_latencies: list[StageLatencyStat] = []
    top_edited_fields: list[CorrectionHotspot] = []
    usage_7d: UsageSummary
    recent_audit: list[AuditEvent] = []


# ---- user administration ----
class UserCreateRequest(Contract):
    display_name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    password: SecretStr = Field(min_length=8)
    role: Role = Role.REVIEWER
    org_id: str | None = Field(default=None, max_length=64)


class UserUpdateRequest(Contract):
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    role: Role | None = None
    active: bool | None = None


class PasswordChangeRequest(Contract):
    current_password: SecretStr
    new_password: SecretStr = Field(min_length=8)


# ---- bootstrap / health ----
class UploadLimits(Contract):
    max_size_bytes: int = 25 * 1024 * 1024
    max_pages: int = 200
    max_batch: int = 20
    allowed_mime_types: list[str] = ["application/pdf"]


class FeatureFlags(Contract):
    auth_mode: Literal["local", "token"] = "local"
    local_llm: bool = True
    webhooks: bool = False
    export_formats: list[str] = ["json", "csv", "xlsx"]
    sovereign_mode: bool = False
    allowed_llm_hosts: list[str] = []


class BootstrapResponse(Contract):
    """Single startup call that hydrates the app."""

    version: str
    user: UserProfile
    settings: UserSettings
    credentials: list[ProviderCredentialView] = []
    document_types: list[DocumentTypeDescriptor]
    models: list[ModelCatalogEntry]
    pipelines: list[PipelineDefinition]
    upload_limits: UploadLimits = UploadLimits()
    features: FeatureFlags = FeatureFlags()


class HealthStatus(Contract):
    status: Literal["ok", "degraded", "down"]
    version: str
    database: bool
    queue_depth: int = 0
    worker_heartbeat_age_s: float | None = None


# ---- queue list / bulk ----
class DocumentSort(StrEnum):
    UPLOADED_DESC = "-uploaded_at"
    UPLOADED_ASC = "uploaded_at"
    UPDATED_DESC = "-updated_at"
    FILENAME_ASC = "filename"
    PRIORITY_DESC = "-priority"


class DocumentListQuery(Contract):
    status: list[DocumentStatus] = []
    document_type: DocumentType | None = None
    search: str | None = Field(None, max_length=200)
    batch_id: str | None = None
    needs_review_only: bool = False
    uploaded_from: datetime | None = None
    uploaded_to: datetime | None = None
    include_deleted: bool = False
    sort: DocumentSort = DocumentSort.UPLOADED_DESC
    cursor: str | None = None
    limit: int = Field(50, ge=1, le=200)


class BulkAction(StrEnum):
    CANCEL = "cancel"
    RETRY = "retry"
    DELETE = "delete"
    APPROVE = "approve"
    RERUN = "rerun"


class BulkActionRequest(Contract):
    action: BulkAction
    document_ids: list[str] = Field(min_length=1, max_length=200)
    rerun_llm: LlmSelection | None = None


class BulkItemResult(Contract):
    document_id: str
    ok: bool
    error: ApiError | None = None


class BulkActionResponse(Contract):
    results: list[BulkItemResult]

    @property
    def failed(self) -> list[BulkItemResult]:
        return [r for r in self.results if not r.ok]


# ---- document detail ----
class RunSummary(Contract):
    run_id: str
    status: NodeStatus
    started_at: datetime | None = None
    finished_at: datetime | None = None
    triggered_by: str = "system"
    llm: LlmSelection | None = None
    nodes: list[PipelineNodeState] = []
    error: ApiError | None = None


class ResultSummary(Contract):
    result_id: str
    version: int
    schema_version: str
    created_at: datetime
    created_by: str
    approval: Approval
    review_summary: ReviewSummary = ReviewSummary()
    failed_checks: int = 0
    link_coverage: float | None = None


class ResultVersionSummary(Contract):
    version: int
    parent_version: int | None = None
    created_at: datetime
    created_by: str
    corrections: int = 0
    llm: LlmSelection | None = None
    failed_checks: int = 0


class TableSummary(Contract):
    id: str
    kind: str
    pages: list[int]
    row_count: int


class LayoutManifest(Contract):
    """Tells the viewer what exists; word-level data is fetched per page (LayoutPageSlice)."""

    artifact_id: str
    pages: list[LayoutPage]
    tables: list[TableSummary] = []


class DocumentDetail(Contract):
    record: DocumentRecord
    current_run: RunSummary | None = None
    current_result: ResultSummary | None = None
    versions: list[ResultVersionSummary] = []
    artifacts: list[Artifact] = []
    layout: LayoutManifest | None = None


class LayoutPageSlice(Contract):
    """Everything the viewer needs for one page. Tables carry only this page's rows."""

    artifact_id: str
    page: LayoutPage
    words: list[LayoutWord]
    lines: list[LayoutLine]
    segments: list[LayoutSegment]
    tables: list[Table] = []
    key_values: list[KeyValue] = []


# ---- save / auth ----
class SaveResultRequest(Contract):
    """Reviewer edits saved as a new result version (optimistic concurrency on base_version)."""

    base_version: int = Field(ge=1)
    extraction: dict[str, Any]
    corrections: list[Correction] = []
    field_meta: dict[JsonPointer, FieldMeta] = {}
    node_ids: dict[JsonPointer, NodeId] = {}
    provenance: ProvenanceMap | None = None  # client-side re-alignment; None = keep current


class LoginRequest(Contract):
    email: str
    password: SecretStr


class TokenResponse(Contract):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserProfile


class TokenClaims(Contract):
    sub: str
    role: Role
    org_id: str | None = None
    iat: int
    exp: int
