# File: apps/api/src/fidp_api/routers/dashboard.py
"""Operations dashboard, LLM usage, and audit log endpoints."""

from __future__ import annotations

import re
from datetime import date, timedelta
from statistics import median
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fidp_contracts.audit import AuditEvent
from fidp_contracts.common import Paged, utcnow
from fidp_contracts.documents import DocumentStatus
from fidp_contracts.llm import UsageSummary
from fidp_contracts.pipeline.jobs import JobStatus
from fidp_contracts.pipeline.kinds import NodeKind
from fidp_contracts.settings import UserProfile
from fidp_contracts.views import (
    CorrectionHotspot,
    DashboardSummary,
    StageLatencyStat,
    StatusCount,
)
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from ..db.mapping import audit_from_row, document_from_row
from ..db.models import (
    AuditEventRow,
    CorrectionRow,
    DocumentRow,
    JobRow,
    RunNodeRow,
    RunRow,
    UserRow,
    WorkerHeartbeatRow,
)
from ..db.usage import usage_summary
from ..dependencies import get_current_user_profile, get_db, get_tenant_scope, tenant_filter

router = APIRouter(prefix="/api/v1", tags=["dashboard"])
_INDEX_RE = re.compile(r"/\d+(?=/|$)")


def _normalize_pointer_pattern(pointer: str) -> str:
    return _INDEX_RE.sub("/*", pointer)


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round(0.95 * (len(ordered) - 1))))
    return round(float(ordered[idx]), 2)


@router.get("/dashboard", response_model=DashboardSummary)
def get_dashboard_summary(
    db: Annotated[Session, Depends(get_db)],
    profile: Annotated[UserProfile, Depends(get_current_user_profile)],
) -> DashboardSummary:
    user_id, org_id = get_tenant_scope(profile)
    doc_scope = tenant_filter(DocumentRow, user_id, org_id)
    now = utcnow()
    since_24h = now - timedelta(hours=24)

    # 1. Status distribution via SQL GROUP BY
    grouped = db.execute(
        select(DocumentRow.status, func.count())
        .where(doc_scope, DocumentRow.deleted_at.is_(None))
        .group_by(DocumentRow.status)
    ).all()
    counts_by_status = {str(st): int(cnt) for st, cnt in grouped}
    status_counts = [
        StatusCount(status=DocumentStatus(st), count=cnt)
        for st, cnt in counts_by_status.items()
        if st in DocumentStatus._value2member_map_
    ]
    total_documents = sum(counts_by_status.values())
    pending_review_count = counts_by_status.get(
        DocumentStatus.NEEDS_REVIEW.value, 0
    ) + counts_by_status.get(DocumentStatus.IN_REVIEW.value, 0)
    failed_count = counts_by_status.get(DocumentStatus.FAILED.value, 0)

    # 2. Processed in last 24h
    processed_statuses = [
        DocumentStatus.NEEDS_REVIEW.value,
        DocumentStatus.IN_REVIEW.value,
        DocumentStatus.APPROVED.value,
        DocumentStatus.EXPORTED.value,
    ]
    processed_24h = int(
        db.execute(
            select(func.count())
            .select_from(DocumentRow)
            .where(
                doc_scope,
                DocumentRow.deleted_at.is_(None),
                DocumentRow.status.in_(processed_statuses),
                DocumentRow.updated_at >= since_24h,
            )
        ).scalar_one()
    )

    # 3. STP rate = approved/exported without human corrections / completed
    completed_statuses = [DocumentStatus.APPROVED.value, DocumentStatus.EXPORTED.value]
    completed_count = int(
        db.execute(
            select(func.count())
            .select_from(DocumentRow)
            .where(
                doc_scope,
                DocumentRow.deleted_at.is_(None),
                DocumentRow.status.in_(completed_statuses),
            )
        ).scalar_one()
    )
    has_corrections = exists().where(CorrectionRow.document_id == DocumentRow.document_id)
    approved_without_edits = int(
        db.execute(
            select(func.count())
            .select_from(DocumentRow)
            .where(
                doc_scope,
                DocumentRow.deleted_at.is_(None),
                DocumentRow.status.in_(completed_statuses),
                ~has_corrections,
            )
        ).scalar_one()
    )
    stp_rate = round(approved_without_edits / completed_count, 4) if completed_count > 0 else 0.0

    # 4. Queue depth & worker heartbeat age
    queue_depth = int(
        db.execute(
            select(func.count())
            .select_from(JobRow)
            .where(JobRow.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]))
        ).scalar_one()
    )
    last_seen = db.execute(select(func.max(WorkerHeartbeatRow.last_seen_at))).scalar()
    worker_heartbeat_age_s = (
        round(max(0.0, (now - last_seen).total_seconds()), 2) if last_seen is not None else None
    )

    # 5. Top 10 documents needing attention (needs_review / failed)
    attn_rows = (
        db.execute(
            select(DocumentRow)
            .where(
                doc_scope,
                DocumentRow.deleted_at.is_(None),
                DocumentRow.status.in_(
                    [DocumentStatus.NEEDS_REVIEW.value, DocumentStatus.FAILED.value]
                ),
            )
            .order_by(DocumentRow.priority.desc(), DocumentRow.uploaded_at.asc())
            .limit(10)
        )
        .scalars()
        .all()
    )
    attention_documents = [document_from_row(r) for r in attn_rows]

    # 6. Stage latencies from RunNodeRow.metrics (never loading ResultRow.extraction)
    node_rows = db.execute(
        select(RunNodeRow.kind, RunNodeRow.metrics)
        .join(RunRow, RunNodeRow.run_id == RunRow.run_id)
        .join(DocumentRow, RunRow.document_id == DocumentRow.document_id)
        .where(
            doc_scope,
            DocumentRow.deleted_at.is_(None),
            RunNodeRow.metrics.is_not(None),
        )
        .order_by(RunNodeRow.id.desc())
        .limit(500)
    ).all()
    latencies_by_kind: dict[str, list[float]] = {}
    for kind_val, metrics in node_rows:
        if isinstance(metrics, dict) and metrics.get("latency_ms") is not None:
            latencies_by_kind.setdefault(str(kind_val), []).append(float(metrics["latency_ms"]))

    stage_latencies: list[StageLatencyStat] = []
    for kind_enum in NodeKind:
        vals = latencies_by_kind.get(kind_enum.value)
        if vals:
            stage_latencies.append(
                StageLatencyStat(
                    kind=kind_enum,
                    median_ms=round(float(median(vals)), 2),
                    p95_ms=_p95(vals),
                )
            )

    # 7. Correction hotspots
    pointer_rows = (
        db.execute(
            select(CorrectionRow.pointer)
            .join(DocumentRow, CorrectionRow.document_id == DocumentRow.document_id)
            .where(doc_scope, DocumentRow.deleted_at.is_(None))
        )
        .scalars()
        .all()
    )
    hotspot_counts: dict[str, int] = {}
    for ptr in pointer_rows:
        pat = _normalize_pointer_pattern(ptr)
        hotspot_counts[pat] = hotspot_counts.get(pat, 0) + 1
    top_edited_fields = [
        CorrectionHotspot(pointer_pattern=pat, edits=cnt)
        for pat, cnt in sorted(hotspot_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    ]

    # 8. 7-day LLM usage summary
    today = now.date()
    usage_7d = usage_summary(db, user_id, today - timedelta(days=6), today)

    # 9. Recent audit events scoped to tenant
    tenant_user_ids = (
        select(UserRow.user_id).where(UserRow.org_id == org_id) if org_id is not None else [user_id]
    )
    audit_cond = (
        AuditEventRow.user_id.in_(tenant_user_ids)
        if org_id is not None
        else AuditEventRow.user_id == user_id
    )
    audit_rows = (
        db.execute(
            select(AuditEventRow)
            .where(audit_cond)
            .order_by(AuditEventRow.created_at.desc())
            .limit(15)
        )
        .scalars()
        .all()
    )
    recent_audit = [audit_from_row(r) for r in audit_rows]

    return DashboardSummary(
        total_documents=total_documents,
        processed_24h=processed_24h,
        stp_rate=stp_rate,
        pending_review_count=pending_review_count,
        failed_count=failed_count,
        queue_depth=queue_depth,
        worker_heartbeat_age_s=worker_heartbeat_age_s,
        status_counts=status_counts,
        attention_documents=attention_documents,
        stage_latencies=stage_latencies,
        top_edited_fields=top_edited_fields,
        usage_7d=usage_7d,
        recent_audit=recent_audit,
    )


@router.get("/usage", response_model=UsageSummary)
def get_usage(
    db: Annotated[Session, Depends(get_db)],
    profile: Annotated[UserProfile, Depends(get_current_user_profile)],
    from_day: date | None = None,
    to_day: date | None = None,
) -> UsageSummary:
    today = utcnow().date()
    end = to_day or today
    start = from_day or (end - timedelta(days=6))
    return usage_summary(db, profile.user_id, start, end)


@router.get("/audit", response_model=Paged[AuditEvent])
def list_audit_events(
    db: Annotated[Session, Depends(get_db)],
    profile: Annotated[UserProfile, Depends(get_current_user_profile)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Paged[AuditEvent]:
    user_id, org_id = get_tenant_scope(profile)
    cond = (
        AuditEventRow.user_id.in_(select(UserRow.user_id).where(UserRow.org_id == org_id))
        if org_id is not None
        else AuditEventRow.user_id == user_id
    )
    total = int(
        db.execute(select(func.count()).select_from(AuditEventRow).where(cond)).scalar_one()
    )
    rows = (
        db.execute(
            select(AuditEventRow)
            .where(cond)
            .order_by(AuditEventRow.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return Paged[AuditEvent](items=[audit_from_row(r) for r in rows], total=total)
