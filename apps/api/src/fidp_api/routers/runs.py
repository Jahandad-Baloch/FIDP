# File: apps/api/src/fidp_api/routers/runs.py
"""Pipeline run inspection, node states, and HITL resume endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fidp_api.worker import get_worker_runner
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.documents import DocumentStatus
from fidp_contracts.pipeline.jobs import ProcessDocumentJob
from fidp_contracts.pipeline.kinds import NodeStatus
from fidp_contracts.pipeline.runs import PipelineRun, RunConfigSnapshot
from fidp_contracts.pipeline.state import HitlAction, HitlDecision
from fidp_contracts.settings import HitlPolicy, LlmProvider, LlmSelection
from fidp_contracts.views import RunSummary
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import queue
from ..db.mapping import run_from_rows
from ..db.models import DocumentRow, RunNodeRow, RunRow
from ..dependencies import get_current_user_id, get_db

router = APIRouter(prefix="/api/v1", tags=["runs"])


@router.get("/runs/{run_id}", response_model=PipelineRun)
def get_run(
    run_id: str,
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> PipelineRun:
    """Fetch complete run details and node execution states for graph visualization."""
    run_row = db.execute(select(RunRow).where(RunRow.run_id == run_id)).scalars().first()
    if not run_row:
        raise HTTPException(status_code=404, detail="Run not found.")

    doc = (
        db.execute(
            select(DocumentRow).where(
                DocumentRow.document_id == run_row.document_id,
                DocumentRow.user_id == user_id,
                DocumentRow.deleted_at.is_(None),
            )
        )
        .scalars()
        .first()
    )
    if not doc:
        raise HTTPException(status_code=403, detail="Inaccessible document run.")

    node_rows = (
        db.execute(
            select(RunNodeRow).where(RunNodeRow.run_id == run_id).order_by(RunNodeRow.id.asc())
        )
        .scalars()
        .all()
    )

    return run_from_rows(run_row, list(node_rows))


@router.get("/documents/{document_id}/runs", response_model=list[RunSummary])
def list_document_runs(
    document_id: str,
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> list[RunSummary]:
    """Fetch run lineage and summaries for a document."""
    doc = (
        db.execute(
            select(DocumentRow).where(
                DocumentRow.document_id == document_id,
                DocumentRow.user_id == user_id,
                DocumentRow.deleted_at.is_(None),
            )
        )
        .scalars()
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    run_rows = (
        db.execute(
            select(RunRow)
            .where(RunRow.document_id == document_id)
            .order_by(RunRow.started_at.desc().nullslast())
        )
        .scalars()
        .all()
    )

    summaries: list[RunSummary] = []
    for r in run_rows:
        node_rows = (
            db.execute(select(RunNodeRow).where(RunNodeRow.run_id == r.run_id)).scalars().all()
        )
        run = run_from_rows(r, list(node_rows))
        summaries.append(
            RunSummary(
                run_id=run.run_id,
                status=run.status,
                started_at=run.started_at,
                finished_at=run.finished_at,
                triggered_by=run.triggered_by,
                nodes=run.nodes,
                error=run.error,
            )
        )
    return summaries


@router.post("/runs/{run_id}/resume", status_code=status.HTTP_200_OK)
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
        run.status = NodeStatus.SUCCEEDED.value
        run.finished_at = now
    elif decision.action == HitlAction.REJECT:
        doc.status = DocumentStatus.CANCELLED.value
        doc.updated_at = now
        run.status = NodeStatus.FAILED.value
        run.finished_at = now
    elif decision.action == HitlAction.RERUN:
        doc.status = DocumentStatus.QUEUED.value
        doc.updated_at = now
        new_run_id = new_id("run")
        effective_type = (
            DocumentType(doc.requested_type)
            if doc.requested_type != "auto"
            else DocumentType.BANK_STATEMENT
        )
        run_cfg = RunConfigSnapshot(
            document_type=effective_type,
            schema_version="1.0",
            pipeline_id=f"{effective_type.value}.default",
            llm=decision.rerun_llm or LlmSelection(provider=LlmProvider.OPENAI, model="gpt-6-luna"),
            hitl=HitlPolicy(auto_approve_when_clean=False),
        )
        new_run = RunRow(
            run_id=new_run_id,
            document_id=doc.document_id,
            config=run_cfg.model_dump(mode="json"),
            status=NodeStatus.PENDING.value,
            started_at=now,
            triggered_by=user_id,
            parent_run_id=run.run_id,
        )
        db.add(new_run)
        doc.current_run_id = new_run_id

        queue.enqueue(
            db,
            payload=ProcessDocumentJob(
                document_id=doc.document_id,
                run_id=new_run_id,
                user_id=user_id,
            ),
            priority=doc.priority,
            now=now,
        )

    # Broadcast live status transitions to SSE consumers
    from fidp_api.pipeline.notify import publish_event
    from fidp_contracts.pipeline.runs import DocumentStatusEvent, RunStatusEvent

    publish_event(
        db,
        DocumentStatusEvent(document_id=doc.document_id, status=DocumentStatus(doc.status)),
        run_id,
    )
    publish_event(
        db,
        RunStatusEvent(run_id=run_id, document_id=doc.document_id, status=NodeStatus(run.status)),
        run_id,
    )

    db.commit()
    return {"status": "ok", "action": decision.action.value}


@router.get("/runs/{run_id}/checkpoint")
def get_run_checkpoint(
    run_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict:
    """Inspects the raw LangGraph state checkpoint stored in PostgreSQL."""
    runner = get_worker_runner()
    config = {"configurable": {"thread_id": run_id}}
    state_snapshot = runner.graph.get_state(config)
    return {
        "run_id": run_id,
        "values": state_snapshot.values if state_snapshot else None,
        "next": state_snapshot.next if state_snapshot else (),
    }
