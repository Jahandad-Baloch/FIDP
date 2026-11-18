# apps/api/src/fidp_api/db/repositories/documents.py
"""Multi-tenant repository for DocumentRecord lifecycle management."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from fidp_contracts.common import utcnow
from fidp_contracts.documents import (
    DetectedType,
    DocumentRecord,
    DocumentStatus,
    ReviewSummary,
    can_transition,
)
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from ..mapping import _j, document_from_row, document_to_row
from ..models import DocumentRow


def _doc_scope(user_id: str, org_id: str | None = None) -> Any:
    if org_id is not None:
        return DocumentRow.org_id == org_id
    return and_(DocumentRow.user_id == user_id, DocumentRow.org_id.is_(None))


class DocumentRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def create(self, doc: DocumentRecord, org_id: str | None = None) -> DocumentRecord:
        row = document_to_row(doc)
        row.org_id = org_id
        self.s.add(row)
        self.s.flush()
        return document_from_row(row)

    def get_by_id(
        self, user_id: str, document_id: str, org_id: str | None = None
    ) -> DocumentRecord | None:
        row = (
            self.s.execute(
                select(DocumentRow).where(
                    _doc_scope(user_id, org_id),
                    DocumentRow.document_id == document_id,
                    DocumentRow.deleted_at.is_(None),
                )
            )
            .scalars()
            .first()
        )
        return document_from_row(row) if row else None

    def get_by_sha256(
        self, user_id: str, sha256: str, org_id: str | None = None
    ) -> DocumentRecord | None:
        row = (
            self.s.execute(
                select(DocumentRow).where(
                    _doc_scope(user_id, org_id),
                    DocumentRow.sha256 == sha256,
                    DocumentRow.deleted_at.is_(None),
                )
            )
            .scalars()
            .first()
        )
        return document_from_row(row) if row else None

    def list(
        self,
        user_id: str,
        *,
        statuses: Sequence[DocumentStatus] | None = None,
        limit: int = 50,
        offset: int = 0,
        org_id: str | None = None,
    ) -> list[DocumentRecord]:
        q = select(DocumentRow).where(
            _doc_scope(user_id, org_id),
            DocumentRow.deleted_at.is_(None),
        )
        if statuses:
            q = q.where(DocumentRow.status.in_([s.value for s in statuses]))
        q = q.order_by(DocumentRow.uploaded_at.desc()).limit(limit).offset(offset)
        rows = self.s.execute(q).scalars().all()
        return [document_from_row(r) for r in rows]

    def update_status(
        self,
        user_id: str,
        document_id: str,
        new_status: DocumentStatus,
        *,
        org_id: str | None = None,
        run_id: str | None = None,
        result_id: str | None = None,
        result_version: int | None = None,
        detected_type: DetectedType | None = None,
        review_summary: ReviewSummary | None = None,
        now: datetime | None = None,
    ) -> DocumentRecord:
        ts = now or utcnow()
        row = (
            self.s.execute(
                select(DocumentRow)
                .where(
                    _doc_scope(user_id, org_id),
                    DocumentRow.document_id == document_id,
                    DocumentRow.deleted_at.is_(None),
                )
                .with_for_update()
            )
            .scalars()
            .one()
        )

        curr = DocumentStatus(row.status)
        if curr != new_status and not can_transition(curr, new_status):
            raise ValueError(
                f"Illegal document status transition: {curr.value} -> {new_status.value}"
            )

        row.status = new_status.value
        row.updated_at = ts
        if run_id is not None:
            row.current_run_id = run_id
        if result_id is not None:
            row.current_result_id = result_id
        if result_version is not None:
            row.current_result_version = result_version
        if detected_type is not None:
            row.detected_type = _j(detected_type)
        if review_summary is not None:
            row.review_summary = _j(review_summary)

        self.s.flush()
        return document_from_row(row)

    def soft_delete(
        self,
        user_id: str,
        document_id: str,
        org_id: str | None = None,
        now: datetime | None = None,
    ) -> bool:
        row = (
            self.s.execute(
                select(DocumentRow).where(
                    _doc_scope(user_id, org_id),
                    DocumentRow.document_id == document_id,
                    DocumentRow.deleted_at.is_(None),
                )
            )
            .scalars()
            .first()
        )
        if not row:
            return False
        row.deleted_at = now or utcnow()
        self.s.flush()
        return True
