# apps/api/src/fidp_api/db/audit.py
"""Central audit event logging utility."""

from __future__ import annotations

from typing import Any

from fidp_contracts.audit import AuditEvent, AuditEventKind
from fidp_contracts.common import new_id, utcnow
from sqlalchemy.orm import Session

from .mapping import audit_to_row


def log_audit_event(
    session: Session,
    user_id: str,
    kind: AuditEventKind,
    document_id: str | None = None,
    details: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> None:
    """Records an immutable audit event in the database."""
    event = AuditEvent(
        event_id=new_id("evt"),
        user_id=user_id,
        kind=kind,
        document_id=document_id,
        details=details or {},
        created_at=utcnow(),
        ip_address=ip_address,
    )
    session.add(audit_to_row(event))
