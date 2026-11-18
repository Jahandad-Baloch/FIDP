# apps/api/src/fidp_api/db/repositories/results.py
"""Repository for versioned ExtractionResults and append-only Corrections."""

from fidp_contracts.doctypes.registry import AnyResult
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mapping import corrections_to_rows, result_to_row, row_to_result
from ..models import CorrectionRow, DocumentRow, ResultRow
from .documents import _doc_scope


class ResultRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def create_version(
        self, user_id: str, result: AnyResult, org_id: str | None = None
    ) -> AnyResult:
        allowed = self.s.execute(
            select(DocumentRow.document_id).where(
                DocumentRow.document_id == result.document_id,
                _doc_scope(user_id, org_id),
            )
        ).scalar()
        if not allowed:
            raise PermissionError("Document does not belong to tenant")

        row = result_to_row(result)
        self.s.add(row)
        self.s.flush()

        c_rows = corrections_to_rows(result)
        if c_rows:
            self.s.add_all(c_rows)
            self.s.flush()

        return row_to_result(row, c_rows)

    def get_current(
        self, user_id: str, document_id: str, org_id: str | None = None
    ) -> AnyResult | None:
        doc = (
            self.s.execute(
                select(DocumentRow).where(
                    DocumentRow.document_id == document_id,
                    _doc_scope(user_id, org_id),
                    DocumentRow.deleted_at.is_(None),
                )
            )
            .scalars()
            .first()
        )
        if not doc or not doc.current_result_id:
            return None

        return self.get_by_id(user_id, doc.current_result_id, org_id=org_id)

    def get_by_id(
        self, user_id: str, result_id: str, org_id: str | None = None
    ) -> AnyResult | None:
        stmt = (
            select(ResultRow)
            .join(DocumentRow, ResultRow.document_id == DocumentRow.document_id)
            .where(
                ResultRow.result_id == result_id,
                _doc_scope(user_id, org_id),
                DocumentRow.deleted_at.is_(None),
            )
        )
        row = self.s.execute(stmt).scalars().first()
        if not row:
            return None

        c_rows = (
            self.s.execute(
                select(CorrectionRow)
                .where(CorrectionRow.result_id == result_id)
                .order_by(CorrectionRow.at.asc())
            )
            .scalars()
            .all()
        )
        return row_to_result(row, list(c_rows))

    def get_by_version(
        self, user_id: str, document_id: str, version: int, org_id: str | None = None
    ) -> AnyResult | None:
        stmt = (
            select(ResultRow)
            .join(DocumentRow, ResultRow.document_id == DocumentRow.document_id)
            .where(
                ResultRow.document_id == document_id,
                ResultRow.version == version,
                _doc_scope(user_id, org_id),
                DocumentRow.deleted_at.is_(None),
            )
        )
        row = self.s.execute(stmt).scalars().first()
        if not row:
            return None

        c_rows = (
            self.s.execute(
                select(CorrectionRow)
                .where(CorrectionRow.result_id == row.result_id)
                .order_by(CorrectionRow.at.asc())
            )
            .scalars()
            .all()
        )
        return row_to_result(row, list(c_rows))
