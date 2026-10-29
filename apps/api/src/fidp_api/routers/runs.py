# File: apps/api/src/fidp_api/routers/runs.py
"""Pipeline run interaction and HITL resume endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fidp_contracts.common import utcnow
from fidp_contracts.documents import DocumentStatus
from fidp_contracts.pipeline.jobs import ProcessDocumentJob
from fidp_contracts.pipeline.state import HitlAction, HitlDecision
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import queue
from ..db.models import DocumentRow, RunRow
from ..dependencies import get_current_user_id, get_db

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])


@router.post("/{run_id}/resume", status_code=status.HTTP_200_OK)
def resume_run(
    run_id: str,
    decision: HitlDecision,
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> dict[str, str]:
    run = db.execute(select(RunRow).where(RunRow.run_id == run_id)).scalars().first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found.")

    doc = (
        db.execute(
            select(DocumentRow).where(
                DocumentRow.document_id == run.document_id,
                DocumentRow.user_id == user_id,
            )
        )
        .scalars()
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    now = utcnow()
    if decision.action in (HitlAction.APPROVE, HitlAction.EDIT_AND_APPROVE):
        doc.status = DocumentStatus.APPROVED.value
        doc.updated_at = now
        run.status = "succeeded"
        run.finished_at = now
    elif decision.action == HitlAction.REJECT:
        doc.status = DocumentStatus.CANCELLED.value
        doc.updated_at = now
        run.status = "failed"
        run.finished_at = now
    elif decision.action == HitlAction.RERUN:
        doc.status = DocumentStatus.QUEUED.value
        doc.updated_at = now
        queue.enqueue(
            db,
            payload=ProcessDocumentJob(
                document_id=doc.document_id,
                run_id=run.run_id,
                user_id=user_id,
            ),
            priority=doc.priority,
            now=now,
        )

    db.commit()
    return {"status": "ok", "action": decision.action.value}
