# File: apps/api/src/fidp_api/routers/documents.py
"""Document intake and management endpoints."""

import hashlib
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fidp_contracts.artifacts import Artifact, ArtifactKind
from fidp_contracts.common import Paged, new_id, utcnow
from fidp_contracts.doctypes import DocumentType, DocumentTypeChoice
from fidp_contracts.documents import DocumentRecord, DocumentStatus, ProcessingMode, ReviewSummary
from fidp_contracts.errors import ErrorCode, make_error
from fidp_contracts.pipeline.jobs import JobStatus, ProcessDocumentJob
from fidp_contracts.pipeline.kinds import NodeStatus
from fidp_contracts.pipeline.runs import RunConfigSnapshot
from fidp_contracts.settings import (
    HitlPolicy,
    LlmProvider,
    LlmSelection,
    PrivacyPolicy,
    Role,
    UserProfile,
)
from fidp_contracts.views import (
    BulkAction,
    BulkActionRequest,
    BulkActionResponse,
    BulkItemResult,
    DocumentDetail,
    ResultSummary,
    RunSummary,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import queue
from ..db.mapping import (
    artifact_from_row,
    artifact_to_row,
    document_from_row,
    document_to_row,
    row_to_result,
    run_from_rows,
)
from ..db.models import (
    ArtifactRow,
    DocumentRow,
    JobRow,
    ResultRow,
    RunNodeRow,
    RunRow,
    UserSettingsRow,
)
from ..dependencies import (
    get_current_user_profile,
    get_db,
    get_storage,
    get_tenant_scope,
    require_role,
    tenant_filter,
)
from ..storage import Storage
from ..tracing import get_current_otel_traceparent, get_current_trace_id, parse_traceparent

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
_BATCH_SUPPORTED_PROVIDERS = {LlmProvider.OPENAI, LlmProvider.ANTHROPIC, LlmProvider.GOOGLE}


@router.post("", response_model=DocumentRecord, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: Annotated[UploadFile, File(...)],
    profile: Annotated[UserProfile, Depends(require_role(Role.ADMIN, Role.REVIEWER))],
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[Storage, Depends(get_storage)],
    requested_type: Annotated[DocumentTypeChoice, Form()] = "auto",
    priority: Annotated[int, Form()] = 0,
    processing_mode: Annotated[ProcessingMode, Form()] = ProcessingMode.REALTIME,
) -> DocumentRecord:
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    sha256 = hashlib.sha256(content).hexdigest()
    user_id, org_id = get_tenant_scope(profile)

    # Deduplication check per tenant (NFR-SEC-3)
    existing = (
        db.execute(
            select(DocumentRow).where(
                tenant_filter(DocumentRow, user_id, org_id),
                DocumentRow.sha256 == sha256,
                DocumentRow.deleted_at.is_(None),
            )
        )
        .scalars()
        .first()
    )
    if existing:
        return document_from_row(existing)

    # Retrieve user settings before creating records so batch provider validation can fail fast
    user_settings_row = (
        db.execute(select(UserSettingsRow).where(UserSettingsRow.user_id == user_id))
        .scalars()
        .first()
    )
    llm_selection = (
        LlmSelection.model_validate(user_settings_row.llm)
        if user_settings_row and user_settings_row.llm
        else LlmSelection(provider=LlmProvider.OPENAI, model="gpt-4o-mini")
    )

    if (
        processing_mode == ProcessingMode.BATCH
        and llm_selection.provider not in _BATCH_SUPPORTED_PROVIDERS
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=make_error(
                ErrorCode.VALIDATION_ERROR,
                f"Batch processing mode is only supported for OpenAI, Anthropic, and Google providers (current: {llm_selection.provider.value}).",
            ).model_dump(mode="json"),
        )

    storage_uri = storage.put(user_id=user_id, content=content, ext="pdf")
    doc_id = new_id("doc")
    artifact_id = new_id("art")
    run_id = new_id("run")
    now = utcnow()

    doc = DocumentRecord(
        document_id=doc_id,
        user_id=user_id,
        filename=file.filename or "uploaded.pdf",
        size_bytes=len(content),
        sha256=sha256,
        source_artifact_id=artifact_id,
        priority=priority,
        requested_type=requested_type,
        processing_mode=processing_mode,
        status=DocumentStatus.QUEUED,
        current_run_id=run_id,
        uploaded_at=now,
        updated_at=now,
    )
    doc_row = document_to_row(doc)
    doc_row.org_id = org_id
    db.add(doc_row)
    db.flush()

    artifact = Artifact(
        artifact_id=artifact_id,
        document_id=doc_id,
        run_id=run_id,
        kind=ArtifactKind.SOURCE_PDF,
        storage_uri=storage_uri,
        sha256=sha256,
        size_bytes=len(content),
        content_type=file.content_type or "application/pdf",
        created_at=now,
    )
    db.add(artifact_to_row(artifact))

    effective_type: DocumentType = (
        DocumentType(requested_type)
        if requested_type != "auto"
        else (
            DocumentType(user_settings_row.default_document_type)
            if user_settings_row and user_settings_row.default_document_type != "auto"
            else DocumentType.BANK_STATEMENT
        )
    )
    hitl_policy = (
        HitlPolicy.model_validate(user_settings_row.hitl)
        if user_settings_row and user_settings_row.hitl
        else HitlPolicy(auto_approve_when_clean=False)
    )
    privacy_policy = (
        PrivacyPolicy.model_validate(user_settings_row.privacy)
        if user_settings_row and user_settings_row.privacy
        else PrivacyPolicy()
    )

    otel_tp = get_current_otel_traceparent()
    current_trace_id = parse_traceparent(otel_tp)[0] if otel_tp else get_current_trace_id()

    run_cfg = RunConfigSnapshot(
        document_type=effective_type,
        schema_version="1.0",
        pipeline_id=f"{effective_type.value}.default",
        llm=llm_selection,
        hitl=hitl_policy,
        privacy=privacy_policy,
    )
    run_row = RunRow(
        run_id=run_id,
        document_id=doc_id,
        config=run_cfg.model_dump(mode="json"),
        status="pending",
        started_at=now,
        triggered_by=user_id,
        trace_id=otel_tp or current_trace_id,
    )
    db.add(run_row)
    db.flush()

    job_payload = ProcessDocumentJob(
        document_id=doc_id,
        run_id=run_id,
        user_id=user_id,
        trace_id=otel_tp or current_trace_id,
    )
    queue.enqueue(db, payload=job_payload, priority=priority, now=now)
    db.commit()

    return doc


@router.get("", response_model=Paged[DocumentRecord])
def list_documents(
    db: Annotated[Session, Depends(get_db)],
    profile: Annotated[UserProfile, Depends(get_current_user_profile)],
    status_filter: Annotated[list[DocumentStatus] | None, Query(alias="status")] = None,
    document_type: DocumentType | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Paged[DocumentRecord]:
    user_id, org_id = get_tenant_scope(profile)
    conditions = [
        tenant_filter(DocumentRow, user_id, org_id),
        DocumentRow.deleted_at.is_(None),
    ]
    if status_filter:
        conditions.append(DocumentRow.status.in_([s.value for s in status_filter]))
    if document_type:
        conditions.append(DocumentRow.requested_type == document_type.value)

    count_q = select(func.count()).select_from(DocumentRow).where(*conditions)
    total_count: int = db.execute(count_q).scalar_one()

    q = (
        select(DocumentRow)
        .where(*conditions)
        .order_by(DocumentRow.uploaded_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = db.execute(q).scalars().all()
    return Paged[DocumentRecord](items=[document_from_row(r) for r in rows], total=total_count)


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document_detail(
    document_id: str,
    db: Annotated[Session, Depends(get_db)],
    profile: Annotated[UserProfile, Depends(get_current_user_profile)],
) -> DocumentDetail:
    user_id, org_id = get_tenant_scope(profile)
    doc_row = (
        db.execute(
            select(DocumentRow).where(
                DocumentRow.document_id == document_id,
                tenant_filter(DocumentRow, user_id, org_id),
                DocumentRow.deleted_at.is_(None),
            )
        )
        .scalars()
        .first()
    )
    if not doc_row:
        raise HTTPException(status_code=404, detail="Document not found.")

    doc_rec = document_from_row(doc_row)
    run_summary: RunSummary | None = None
    if doc_row.current_run_id:
        r_row = (
            db.execute(select(RunRow).where(RunRow.run_id == doc_row.current_run_id))
            .scalars()
            .first()
        )
        if r_row:
            node_rows = (
                db.execute(select(RunNodeRow).where(RunNodeRow.run_id == r_row.run_id))
                .scalars()
                .all()
            )
            run = run_from_rows(r_row, list(node_rows))
            run_summary = RunSummary(
                run_id=run.run_id,
                status=run.status,
                started_at=run.started_at,
                finished_at=run.finished_at,
                triggered_by=run.triggered_by,
                nodes=run.nodes,
                error=run.error,
            )

    result_summary: ResultSummary | None = None
    if doc_row.current_result_id:
        res_row = (
            db.execute(select(ResultRow).where(ResultRow.result_id == doc_row.current_result_id))
            .scalars()
            .first()
        )
        if res_row:
            res = row_to_result(res_row)
            result_summary = ResultSummary(
                result_id=res.result_id,
                version=res.version,
                schema_version=res.schema_version,
                created_at=res.created_at,
                created_by=res.created_by,
                approval=res.approval,
                review_summary=doc_rec.review_summary or ReviewSummary(),
                failed_checks=len(res.validation.failed),
            )

    art_rows = (
        db.execute(select(ArtifactRow).where(ArtifactRow.document_id == document_id))
        .scalars()
        .all()
    )
    return DocumentDetail(
        record=doc_rec,
        current_run=run_summary,
        current_result=result_summary,
        artifacts=[artifact_from_row(a) for a in art_rows],
    )


@router.post("/bulk", response_model=BulkActionResponse)
def execute_bulk_action(
    req: BulkActionRequest,
    db: Annotated[Session, Depends(get_db)],
    profile: Annotated[UserProfile, Depends(require_role(Role.ADMIN, Role.REVIEWER))],
) -> BulkActionResponse:
    user_id, org_id = get_tenant_scope(profile)
    results: list[BulkItemResult] = []
    now = utcnow()

    for doc_id in req.document_ids:
        doc = (
            db.execute(
                select(DocumentRow).where(
                    DocumentRow.document_id == doc_id,
                    tenant_filter(DocumentRow, user_id, org_id),
                    DocumentRow.deleted_at.is_(None),
                )
            )
            .scalars()
            .first()
        )
        if not doc:
            results.append(
                BulkItemResult(
                    document_id=doc_id,
                    ok=False,
                    error=make_error(ErrorCode.NOT_FOUND, "Document not found or inaccessible"),
                )
            )
            continue

        try:
            if req.action == BulkAction.CANCEL:
                if doc.status in (DocumentStatus.QUEUED.value, DocumentStatus.PROCESSING.value):
                    doc.status = DocumentStatus.CANCELLED.value
                    doc.updated_at = now
                    active_jobs = (
                        db.execute(
                            select(JobRow).where(
                                JobRow.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value])
                            )
                        )
                        .scalars()
                        .all()
                    )
                    for job in active_jobs:
                        payload = job.payload or {}
                        if payload.get("document_id") == doc_id:
                            queue.cancel(db, job.job_id, now=now)
                results.append(BulkItemResult(document_id=doc_id, ok=True))

            elif req.action in (BulkAction.RETRY, BulkAction.RERUN):
                new_run_id = new_id("run")
                user_settings_row = (
                    db.execute(select(UserSettingsRow).where(UserSettingsRow.user_id == user_id))
                    .scalars()
                    .first()
                )
                configured_llm = (
                    LlmSelection.model_validate(user_settings_row.llm)
                    if user_settings_row and user_settings_row.llm
                    else LlmSelection(provider=LlmProvider.OPENAI, model="gpt-4o-mini")
                )
                configured_hitl = (
                    HitlPolicy.model_validate(user_settings_row.hitl)
                    if user_settings_row and user_settings_row.hitl
                    else HitlPolicy(auto_approve_when_clean=False)
                )
                configured_privacy = (
                    PrivacyPolicy.model_validate(user_settings_row.privacy)
                    if user_settings_row and user_settings_row.privacy
                    else PrivacyPolicy()
                )
                effective_type = (
                    DocumentType(doc.requested_type)
                    if doc.requested_type != "auto"
                    else (
                        DocumentType(user_settings_row.default_document_type)
                        if user_settings_row and user_settings_row.default_document_type != "auto"
                        else DocumentType.BANK_STATEMENT
                    )
                )
                run_cfg = RunConfigSnapshot(
                    document_type=effective_type,
                    schema_version="1.0",
                    pipeline_id=f"{effective_type.value}.default",
                    llm=req.rerun_llm or configured_llm,
                    hitl=configured_hitl,
                    privacy=configured_privacy,
                )
                db.add(
                    RunRow(
                        run_id=new_run_id,
                        document_id=doc_id,
                        config=run_cfg.model_dump(mode="json"),
                        status=NodeStatus.PENDING.value,
                        started_at=now,
                        triggered_by=user_id,
                    )
                )
                doc.status = DocumentStatus.QUEUED.value
                doc.error = None
                doc.current_run_id = new_run_id
                doc.updated_at = now
                queue.enqueue(
                    db,
                    payload=ProcessDocumentJob(
                        document_id=doc_id, run_id=new_run_id, user_id=user_id
                    ),
                    priority=doc.priority,
                    now=now,
                )
                results.append(BulkItemResult(document_id=doc_id, ok=True))

            elif req.action == BulkAction.DELETE:
                doc.deleted_at = now
                doc.updated_at = now
                results.append(BulkItemResult(document_id=doc_id, ok=True))

            elif req.action == BulkAction.APPROVE:
                doc.status = DocumentStatus.APPROVED.value
                doc.updated_at = now
                results.append(BulkItemResult(document_id=doc_id, ok=True))

        except Exception as exc:
            results.append(
                BulkItemResult(
                    document_id=doc_id,
                    ok=False,
                    error=make_error(ErrorCode.INTERNAL, str(exc)),
                )
            )

    db.commit()
    return BulkActionResponse(results=results)
