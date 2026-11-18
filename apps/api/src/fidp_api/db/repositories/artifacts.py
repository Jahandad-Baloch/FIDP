# File: apps/api/src/fidp_api/db/repositories/artifacts.py
"""Artifact metadata repository with tenant-level authorization checks."""

from fidp_contracts.artifacts import Artifact
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mapping import artifact_from_row, artifact_to_row
from ..models import ArtifactRow, DocumentRow
from .documents import _doc_scope


class ArtifactRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def create_artifact(
        self, user_id: str, artifact: Artifact, org_id: str | None = None
    ) -> Artifact:
        allowed = self.s.execute(
            select(DocumentRow.document_id).where(
                DocumentRow.document_id == artifact.document_id,
                _doc_scope(user_id, org_id),
            )
        ).scalar()
        if not allowed:
            raise PermissionError("Document does not belong to tenant")

        row = artifact_to_row(artifact)
        self.s.add(row)
        self.s.flush()
        return artifact_from_row(row)

    def get_artifact(
        self, user_id: str, artifact_id: str, org_id: str | None = None
    ) -> Artifact | None:
        stmt = (
            select(ArtifactRow)
            .join(DocumentRow, ArtifactRow.document_id == DocumentRow.document_id)
            .where(
                ArtifactRow.artifact_id == artifact_id,
                _doc_scope(user_id, org_id),
                DocumentRow.deleted_at.is_(None),
            )
        )
        row = self.s.execute(stmt).scalars().first()
        return artifact_from_row(row) if row else None

    def list_for_document(
        self, user_id: str, document_id: str, org_id: str | None = None
    ) -> list[Artifact]:
        stmt = (
            select(ArtifactRow)
            .join(DocumentRow, ArtifactRow.document_id == DocumentRow.document_id)
            .where(
                ArtifactRow.document_id == document_id,
                _doc_scope(user_id, org_id),
                DocumentRow.deleted_at.is_(None),
            )
            .order_by(ArtifactRow.created_at.asc())
        )
        rows = self.s.execute(stmt).scalars().all()
        return [artifact_from_row(r) for r in rows]
