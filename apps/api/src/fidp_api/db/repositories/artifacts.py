# File: apps/api/src/fidp_api/db/repositories/artifacts.py
"""Artifact metadata repository with user-level authorization checks."""

from fidp_contracts.artifacts import Artifact
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mapping import artifact_from_row, artifact_to_row
from ..models import ArtifactRow, DocumentRow


class ArtifactRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def create_artifact(self, user_id: str, artifact: Artifact) -> Artifact:
        owner = self.s.execute(
            select(DocumentRow.user_id).where(DocumentRow.document_id == artifact.document_id)
        ).scalar()
        if owner != user_id:
            raise PermissionError("Document does not belong to user")

        row = artifact_to_row(artifact)
        self.s.add(row)
        self.s.flush()
        return artifact_from_row(row)

    def get_artifact(self, user_id: str, artifact_id: str) -> Artifact | None:
        stmt = (
            select(ArtifactRow)
            .join(DocumentRow, ArtifactRow.document_id == DocumentRow.document_id)
            .where(
                ArtifactRow.artifact_id == artifact_id,
                DocumentRow.user_id == user_id,
                DocumentRow.deleted_at.is_(None),
            )
        )
        row = self.s.execute(stmt).scalars().first()
        return artifact_from_row(row) if row else None

    def list_for_document(self, user_id: str, document_id: str) -> list[Artifact]:
        stmt = (
            select(ArtifactRow)
            .join(DocumentRow, ArtifactRow.document_id == DocumentRow.document_id)
            .where(
                ArtifactRow.document_id == document_id,
                DocumentRow.user_id == user_id,
                DocumentRow.deleted_at.is_(None),
            )
            .order_by(ArtifactRow.created_at.asc())
        )
        rows = self.s.execute(stmt).scalars().all()
        return [artifact_from_row(r) for r in rows]
