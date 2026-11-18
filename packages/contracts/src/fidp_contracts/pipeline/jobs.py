# FILE: packages/contracts/src/fidp_contracts/pipeline/jobs.py
"""Postgres-backed work queue contracts."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, TypeVar

from pydantic import Field

from ..common import ApiError, Contract

PayloadT = TypeVar("PayloadT", bound="JobPayload", default="JobPayload")


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobKind(StrEnum):
    PROCESS_DOCUMENT = "process_document"
    EXPORT = "export"
    WEBHOOK_DELIVERY = "webhook_delivery"
    BATCH_SUBMIT = "batch_submit"
    POLL_PROVIDER_BATCH = "poll_provider_batch"


class BatchSubmitJob(Contract):
    kind: Literal["batch_submit"] = "batch_submit"
    batch_id: str
    user_id: str


class PollProviderBatchJob(Contract):
    kind: Literal["poll_provider_batch"] = "poll_provider_batch"
    batch_id: str
    provider_batch_id: str
    user_id: str


class RetryPolicy(Contract):
    max_attempts: int = Field(default=3, ge=1)
    base_delay_s: float = Field(default=5.0, ge=0)
    factor: float = Field(default=2.0, ge=1)
    max_delay_s: float = Field(default=300.0, ge=0)
    stale_after_s: float = Field(
        default=900.0, gt=0
    )  # a running job with no heartbeat is reclaimed

    def delay_for(self, attempt: int) -> float:
        """Delay before retry after the given (1-based) failed attempt."""
        return min(self.max_delay_s, self.base_delay_s * self.factor ** max(0, attempt - 1))


class ProcessDocumentJob(Contract):
    kind: Literal["process_document"] = "process_document"
    document_id: str
    run_id: str
    user_id: str
    trace_id: str | None = None


class ExportJob(Contract):
    kind: Literal["export"] = "export"
    document_id: str
    result_id: str
    format: str
    user_id: str


class WebhookDeliveryJob(Contract):
    kind: Literal["webhook_delivery"] = "webhook_delivery"
    endpoint_id: str
    event_type: str
    body: dict[str, Any]


JobPayload = Annotated[
    ProcessDocumentJob | ExportJob | WebhookDeliveryJob | BatchSubmitJob | PollProviderBatchJob,
    Field(discriminator="kind"),
]


class Job[PayloadT: JobPayload](Contract):
    job_id: str
    kind: JobKind
    status: JobStatus = JobStatus.QUEUED
    priority: int = 0
    payload: PayloadT
    idempotency_key: str | None = None
    attempts: int = 0
    max_attempts: int = 3
    run_after: datetime
    locked_by: str | None = None
    locked_at: datetime | None = None
    # B-01 FIX: Monotonically increasing lease fence token to prevent split-brain updates
    fence_token: int = 1
    last_error: ApiError | None = None
    created_at: datetime
    updated_at: datetime
