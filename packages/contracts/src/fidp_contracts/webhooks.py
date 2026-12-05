# FILE: packages/contracts/src/fidp_contracts/webhooks.py
"""Webhook contracts. The signing secret is shown exactly once, at creation."""

from datetime import datetime
from enum import StrEnum
from typing import Any
from urllib.parse import urlparse

from pydantic import Field, field_validator

from .common import ApiError, Contract


class WebhookEventType(StrEnum):
    DOCUMENT_NEEDS_REVIEW = "document.needs_review"
    DOCUMENT_APPROVED = "document.approved"
    DOCUMENT_FAILED = "document.failed"
    EXPORT_READY = "export.ready"


class WebhookEndpointCreate(Contract):
    url: str = Field(max_length=2048)
    description: str = ""
    events: list[WebhookEventType] = Field(min_length=1)

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        u = urlparse(v)
        local = u.hostname in ("localhost", "127.0.0.1")
        if (
            not u.hostname
            or u.scheme not in ("http", "https")
            or (u.scheme == "http" and not local)
        ):
            raise ValueError("webhook url must be https (http is allowed only for localhost)")
        return v

    @field_validator("events")
    @classmethod
    def _unique(cls, v: list[WebhookEventType]) -> list[WebhookEventType]:
        if len(set(v)) != len(v):
            raise ValueError("duplicate events")
        return v


class WebhookEndpoint(Contract):
    endpoint_id: str
    user_id: str
    url: str
    description: str = ""
    events: list[WebhookEventType]
    active: bool = True
    secret_last4: str = Field(max_length=4)
    failure_count: int = 0
    disabled_at: datetime | None = None  # auto-disabled after repeated failures
    created_at: datetime


class WebhookEndpointCreated(Contract):
    endpoint: WebhookEndpoint
    signing_secret: str  # returned once; only an encrypted copy is stored


class WebhookDeliveryStatus(StrEnum):
    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"  # will retry
    ABANDONED = "abandoned"  # retries exhausted


class WebhookDelivery(Contract):
    delivery_id: str
    endpoint_id: str
    event_id: str
    event_type: WebhookEventType
    status: WebhookDeliveryStatus = WebhookDeliveryStatus.PENDING
    attempts: int = 0
    response_status: int | None = None
    last_error: ApiError | None = None
    next_attempt_at: datetime | None = None
    created_at: datetime
    delivered_at: datetime | None = None


class WebhookPayload(Contract):
    """The signed request body sent to the customer's endpoint."""

    id: str  # event id; receivers dedupe on this
    type: WebhookEventType
    created_at: datetime
    api_version: str = "2026-10-01"
    data: dict[str, Any]
