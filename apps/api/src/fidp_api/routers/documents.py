# File: apps/api/src/fidp_api/routers/documents.py
"""Document intake and management endpoints."""

import hashlib
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile, status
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
    ResultVersionSummary,  # NEW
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
    CorrectionRow,  # NEW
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
from ..rate_limit import enforce_tenant_rate_limit
from ..settings import get_settings
from ..storage import Storage
from ..tracing import get_current_otel_traceparent, get_current_trace_id, parse_traceparent

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
_BATCH_SUPPORTED_PROVIDERS = {LlmProvider.OPENAI, LlmProvider.ANTHROPIC, LlmProvider.GOOGLE}


@router.post(
    "",
    response_model=DocumentRecord,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_tenant_rate_limit)],
)
async def upload_document(
    file: Annotated[UploadFile, File(...)],
    profile: Annotated[UserProfile, Depends(require_role(Role.ADMIN, Role.REVIEWER))],
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[Storage, Depends(get_storage)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    requested_type: Annotated[DocumentTypeChoice, Form()] = "auto",
    priority: Annotated[int, Form()] = 0,
    processing_mode: Annotated[ProcessingMode, Form()] = ProcessingMode.REALTIME,
    on_duplicate: Annotated[Literal["dedupe", "rerun"], Form()] = "dedupe",
    provider: Annotated[LlmProvider | None, Form()] = None,
    model: Annotated[str | None, Form()] = None,
    batch_id: Annotated[str | None, Form()] = None,
) -> DocumentRecord:
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    sha256 = hashlib.sha256(content).hexdigest()
    user_id, org_id = get_tenant_scope(profile)
    scoped_idem_key = (
        f"upload:{org_id or user_id}:{idempotency_key.strip()}"
        if idempotency_key and idempotency_key.strip()
        else None
    )
    # 1. HTTP Idempotency-Key replay check (before reading/storing bytes)
    if scoped_idem_key:
        prior_job = (
            db.execute(select(JobRow).where(JobRow.idempotency_key == scoped_idem_key))
            .scalars()
            .first()
        )
        if prior_job and isinstance(prior_job.payload, dict):
            prior_doc_id = prior_job.payload.get("document_id")
            if prior_doc_id:
                prior_doc = db.get(DocumentRow, prior_doc_id)
                if prior_doc and prior_doc.deleted_at is None:
                    return document_from_row(prior_doc)

    # 2. Queue depth backpressure guard (503 + Retry-After)
    active_depth = int(
        db.execute(
            select(func.count())
            .select_from(JobRow)
            .where(JobRow.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]))
        ).scalar_one()
    )
    max_depth = get_settings().max_queue_depth
    if active_depth >= max_depth:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=make_error(
                ErrorCode.PROVIDER_UNAVAILABLE,
                f"Work queue saturated ({active_depth}/{max_depth} active jobs). Retry shortly.",
            ).model_dump(mode="json"),
            headers={"Retry-After": "30"},
        )

    # Resolve settings + effective LLM once, before dedupe handling:
    # the rerun branch needs llm/hitl/privacy too.
    user_settings_row = (
        db.execute(select(UserSettingsRow).where(UserSettingsRow.user_id == user_id))
        .scalars()
        .first()
    )
    base_llm = (
        LlmSelection.model_validate(user_settings_row.llm)
        if user_settings_row and user_settings_row.llm
        else LlmSelection(provider=LlmProvider.OPENAI, model="gpt-4o-mini")
    )
    if provider is not None and model and model.strip():
        same = base_llm.provider == provider
        llm_selection = LlmSelection(
            provider=provider,
            model=model.strip(),
            temperature=base_llm.temperature,
            # Endpoint/reasoning knobs are provider-specific; never leak them across providers.
            base_url=base_llm.base_url if same else None,
            reasoning_effort=base_llm.reasoning_effort if same else None,
            thinking_budget=base_llm.thinking_budget if same else None,
        )
    else:
        llm_selection = base_llm

    if (
        processing_mode == ProcessingMode.BATCH
        and llm_selection.provider not in _BATCH_SUPPORTED_PROVIDERS
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=make_error(
                ErrorCode.VALIDATION_ERROR,
                f"Batch processing mode is only supported for OpenAI, Anthropic, and Google "
                f"providers (current: {llm_selection.provider.value}).",
            ).model_dump(mode="json"),
        )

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
        if on_duplicate == "rerun" and existing.status not in (
            DocumentStatus.QUEUED.value,
            DocumentStatus.PROCESSING.value,
        ):
            now = utcnow()
            new_run_id = new_id("run")
            if requested_type != "auto":
                effective_type = DocumentType(requested_type)
            elif existing.requested_type != "auto":
                effective_type = DocumentType(existing.requested_type)
            elif existing.detected_type:
                effective_type = DocumentType(existing.detected_type.get("type", "bank_statement"))
            else:
                effective_type = DocumentType.BANK_STATEMENT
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
            trace_id = parse_traceparent(otel_tp)[0] if otel_tp else get_current_trace_id()
            run_cfg = RunConfigSnapshot(
                document_type=effective_type,
                schema_version="1.0",
                pipeline_id=f"{effective_type.value}.default",
                llm=llm_selection,
                hitl=hitl_policy,
                privacy=privacy_policy,
            )
            db.add(
                RunRow(
                    run_id=new_run_id,
                    document_id=existing.document_id,
                    config=run_cfg.model_dump(mode="json"),
                    status=NodeStatus.PENDING.value,
                    started_at=now,
                    triggered_by=user_id,
                    parent_run_id=existing.current_run_id,
                    trace_id=otel_tp or trace_id,
                )
            )
            existing.status = DocumentStatus.QUEUED.value
            existing.processing_mode = processing_mode.value
            existing.error = None
            existing.current_run_id = new_run_id
            existing.updated_at = now
            if batch_id:
                existing.batch_id = batch_id
            queue.enqueue(
                db,
                payload=ProcessDocumentJob(
                    document_id=existing.document_id,
                    run_id=new_run_id,
                    user_id=user_id,
                    trace_id=otel_tp or trace_id,
                ),
                # Preserve the stored priority; the form default (0) must not downgrade it.
                priority=existing.priority,
                idempotency_key=scoped_idem_key,
                now=now,
            )
            db.commit()
            rec = document_from_row(existing)
            rec.llm = llm_selection
            return rec

        # dedupe (or rerun requested while a run is already in flight)
        rec = document_from_row(existing)
        if existing.current_run_id:
            r = db.get(RunRow, existing.current_run_id)  # identity-map cached, cheap
            rec.llm = _llm_from_run_config(r.config if r else None)
        return rec

    # ---- fresh upload ----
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
        batch_id=batch_id,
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
    effective_type = (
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
    db.add(
        RunRow(
            run_id=run_id,
            document_id=doc_id,
            config=run_cfg.model_dump(mode="json"),
            status=NodeStatus.PENDING.value,
            started_at=now,
            triggered_by=user_id,
            trace_id=otel_tp or current_trace_id,
        )
    )
    db.flush()
    queue.enqueue(
        db,
        payload=ProcessDocumentJob(
            document_id=doc_id,
            run_id=run_id,
            user_id=user_id,
            trace_id=otel_tp or current_trace_id,
        ),
        priority=priority,
        now=now,
    )
    db.commit()
    doc.llm = llm_selection
    return doc


@router.get("", response_model=Paged[DocumentRecord])
def list_documents(
    db: Annotated[Session, Depends(get_db)],
    profile: Annotated[UserProfile, Depends(get_current_user_profile)],
    status_filter: Annotated[list[DocumentStatus] | None, Query(alias="status")] = None,
    document_type: DocumentType | None = None,
    batch_id: str | None = None,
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
    if batch_id:
        conditions.append(DocumentRow.batch_id == batch_id)

    total_count: int = db.execute(
        select(func.count()).select_from(DocumentRow).where(*conditions)
    ).scalar_one()
    rows = (
        db.execute(
            select(DocumentRow)
            .where(*conditions)
            .order_by(DocumentRow.uploaded_at.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )

    run_ids = [r.current_run_id for r in rows if r.current_run_id]
    llm_by_run: dict[str, LlmSelection | None] = {}
    if run_ids:
        for rid, cfg in db.execute(
            select(RunRow.run_id, RunRow.config).where(RunRow.run_id.in_(run_ids))
        ).all():
            llm_by_run[rid] = _llm_from_run_config(cfg)

    items: list[DocumentRecord] = []
    for r in rows:
        rec = document_from_row(r)
        if r.current_run_id:
            rec.llm = llm_by_run.get(r.current_run_id)
        items.append(rec)
    return Paged[DocumentRecord](items=items, total=total_count)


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
            doc_rec.llm = run.config.llm
            run_summary = RunSummary(
                run_id=run.run_id,
                status=run.status,
                started_at=run.started_at,
                finished_at=run.finished_at,
                triggered_by=run.triggered_by,
                llm=run.config.llm,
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

    # Version history: metadata columns only — never load extraction/provenance
    # JSONB blobs here (they can be hundreds of KB per version).
    ver_rows = db.execute(
        select(
            ResultRow.result_id,
            ResultRow.run_id,
            ResultRow.version,
            ResultRow.parent_version,
            ResultRow.created_at,
            ResultRow.created_by,
            ResultRow.validation,
        )
        .where(ResultRow.document_id == document_id)
        .order_by(ResultRow.version.desc())
    ).all()
    versions: list[ResultVersionSummary] = []
    if ver_rows:
        corr_counts = dict(
            db.execute(
                select(CorrectionRow.result_id, func.count())
                .where(CorrectionRow.document_id == document_id)
                .group_by(CorrectionRow.result_id)
            ).all()
        )
        ver_run_ids = {vr.run_id for vr in ver_rows}
        ver_llm: dict[str, LlmSelection | None] = {}
        if ver_run_ids:
            for rid, cfg in db.execute(
                select(RunRow.run_id, RunRow.config).where(RunRow.run_id.in_(ver_run_ids))
            ).all():
                ver_llm[rid] = _llm_from_run_config(cfg)
        versions = [
            ResultVersionSummary(
                version=vr.version,
                parent_version=vr.parent_version,
                created_at=vr.created_at,
                created_by=vr.created_by,
                corrections=int(corr_counts.get(vr.result_id, 0)),
                llm=ver_llm.get(vr.run_id),
                failed_checks=sum(
                    1
                    for c in (vr.validation or {}).get("checks", [])
                    if isinstance(c, dict) and c.get("status") == "failed"
                ),
            )
            for vr in ver_rows
        ]

    art_rows = (
        db.execute(select(ArtifactRow).where(ArtifactRow.document_id == document_id))
        .scalars()
        .all()
    )
    return DocumentDetail(
        record=doc_rec,
        current_run=run_summary,
        current_result=result_summary,
        versions=versions,
        artifacts=[artifact_from_row(a) for a in art_rows],
    )


@router.post(
    "/bulk", response_model=BulkActionResponse, dependencies=[Depends(enforce_tenant_rate_limit)]
)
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


def _llm_from_run_config(config: dict[str, Any] | None) -> LlmSelection | None:
    if not config or not isinstance(config.get("llm"), dict):
        return None
    try:
        return LlmSelection.model_validate(config["llm"])
    except Exception:
        return None
