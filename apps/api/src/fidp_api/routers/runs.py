# File: apps/api/src/fidp_api/routers/runs.py
"""Pipeline run inspection, node states, and HITL resume endpoints."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from fidp_api.pipeline.notify import publish_event
from fidp_api.pipeline.runner import get_pipeline_runner
from fidp_contracts.audit import AuditEventKind
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.documents import DocumentStatus
from fidp_contracts.pipeline.jobs import ProcessDocumentJob
from fidp_contracts.pipeline.kinds import NodeStatus
from fidp_contracts.pipeline.runs import (
    DocumentStatusEvent,
    PipelineRun,
    RunConfigSnapshot,
    RunStatusEvent,
)
from fidp_contracts.pipeline.state import HitlAction, HitlDecision
from fidp_contracts.settings import (
    HitlPolicy,
    LlmProvider,
    LlmSelection,
    PrivacyPolicy,
    UserProfile,
)
from fidp_contracts.views import RunSummary
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import queue
from ..db.audit import log_audit_event
from ..db.mapping import run_from_rows
from ..db.models import DocumentRow, LlmCallRow, ResultRow, RunNodeRow, RunRow
from ..dependencies import (
    get_current_user_id,
    get_current_user_profile,
    get_db,
    get_tenant_scope,
    tenant_filter,
)
from ..rate_limit import enforce_tenant_rate_limit
from ..settings import get_settings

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
                llm=run.config.llm,
                nodes=run.nodes,
                error=run.error,
            )
        )
    return summaries


@router.post(
    "/runs/{run_id}/resume",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(enforce_tenant_rate_limit)],
)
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
                DocumentRow.deleted_at.is_(None),
            )
        )
        .scalars()
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    # Guard: only runs paused at HITL gate can be resumed
    if run.status != NodeStatus.WAITING_HUMAN.value and decision.action != HitlAction.RERUN:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot resume run with status '{run.status}'. Run must be in 'waiting_human'.",
        )

    # Guard: edit_and_approve must match the current document result version
    if (
        decision.action == HitlAction.EDIT_AND_APPROVE
        and decision.result_version is not None
        and decision.result_version != doc.current_result_version
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Result version mismatch: decision referenced v{decision.result_version}, "
                f"but current result is v{doc.current_result_version}."
            ),
        )

    now = utcnow()

    if decision.action in (HitlAction.APPROVE, HitlAction.EDIT_AND_APPROVE):
        log_audit_event(
            db,
            user_id,
            AuditEventKind.APPROVAL,
            document_id=doc.document_id,
            details={"run_id": run_id, "action": decision.action.value},
        )

        doc.status = DocumentStatus.APPROVED.value
        doc.updated_at = now
        run.status = NodeStatus.SUCCEEDED.value
        run.finished_at = now

        # Clear review queue and mark unedited field_meta entries confirmed
        if doc.current_result_id:
            res_row = (
                db.execute(select(ResultRow).where(ResultRow.result_id == doc.current_result_id))
                .scalars()
                .first()
            )
            if res_row:
                if res_row.field_meta:
                    # Build fresh inner dicts so SQLAlchemy detects the JSONB change
                    # (preserving "edited" on human-modified fields).
                    updated_meta: dict[str, Any] = {}
                    for ptr, val in res_row.field_meta.items():
                        if isinstance(val, dict):
                            next_state = (
                                "edited" if val.get("review_state") == "edited" else "confirmed"
                            )
                            updated_meta[ptr] = {**val, "review_state": next_state}
                        else:
                            updated_meta[ptr] = val
                    res_row.field_meta = updated_meta

                res_row.approval = {
                    "status": "approved",
                    "by": user_id,
                    "at": now.isoformat(),
                }

            clean_summary = {
                "pending": 0,
                "low_confidence": 0,
                "ambiguous": 0,
                "fuzzy": 0,
                "unlinked": 0,
                "failed_checks": 0,
                "always_review": 0,
            }
            doc.review_summary = clean_summary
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
            llm=decision.rerun_llm
            or LlmSelection(provider=LlmProvider.OPENAI, model="gpt-4o-mini"),
            hitl=HitlPolicy(auto_approve_when_clean=False),
            privacy=PrivacyPolicy(),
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
            idempotency_key=f"rerun_{doc.document_id}_{new_run_id}",
            now=now,
        )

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
    db: Annotated[Session, Depends(get_db)],
    profile: Annotated[UserProfile, Depends(get_current_user_profile)],
) -> dict[str, Any]:
    _verify_run_access(db, run_id, profile)
    runner = get_pipeline_runner(get_settings().database_url)
    config = {"configurable": {"thread_id": run_id}}
    state_snapshot = runner.graph.get_state(config)
    return {
        "run_id": run_id,
        "values": state_snapshot.values if state_snapshot else None,
        "next": state_snapshot.next if state_snapshot else (),
    }


@router.get("/runs/{run_id}/reasoning")
def get_run_reasoning(
    run_id: str,
    db: Annotated[Session, Depends(get_db)],
    profile: Annotated[UserProfile, Depends(get_current_user_profile)],
) -> dict[str, Any]:
    """Returns actual model reasoning text and token accounting for this run."""
    run, _ = _verify_run_access(db, run_id, profile)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found.")

    call = (
        db.execute(
            select(LlmCallRow)
            .where(LlmCallRow.run_id == run_id)
            .order_by(LlmCallRow.started_at.desc())
        )
        .scalars()
        .first()
    )

    if not call:
        return {
            "run_id": run_id,
            "model": run.config.get("llm", {}).get("model", "N/A"),
            "reasoning": None,
            "latency_ms": 0,
            "tokens_in": 0,
            "tokens_out": 0,
            "cost_usd": None,
        }

    return {
        "run_id": run_id,
        "model": call.model,
        "reasoning": call.reasoning,
        "latency_ms": call.latency_ms,
        "tokens_in": call.tokens_in,
        "tokens_out": call.tokens_out,
        "tokens_reasoning": call.tokens_reasoning,
        "cost_usd": call.cost_usd,
    }


def _verify_run_access(
    db: Session, run_id: str, profile: UserProfile
) -> tuple[RunRow, DocumentRow]:
    run_row = db.execute(select(RunRow).where(RunRow.run_id == run_id)).scalars().first()
    if not run_row:
        raise HTTPException(status_code=404, detail="Run not found.")
    user_id, org_id = get_tenant_scope(profile)
    doc = (
        db.execute(
            select(DocumentRow).where(
                DocumentRow.document_id == run_row.document_id,
                tenant_filter(DocumentRow, user_id, org_id),
                DocumentRow.deleted_at.is_(None),
            )
        )
        .scalars()
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Run not found.")
    return run_row, doc
