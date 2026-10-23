# FILE: packages/contracts/src/fidp_contracts/audit.py
"""Audit event contract for system, user and compliance tracking."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from .common import Contract


class AuditEventKind(StrEnum):
    LOGIN = "login"
    SETTINGS_CHANGE = "settings_change"
    CREDENTIAL_CREATED = "credential_created"
    APPROVAL = "approval"
    CORRECTION = "correction"
    EXPORT = "export"


class AuditEvent(Contract):
    event_id: str
    user_id: str
    kind: AuditEventKind
    document_id: str | None = None
    details: dict[str, Any] = {}
    created_at: datetime
    ip_address: str | None = None
