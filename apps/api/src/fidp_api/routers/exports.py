# apps/api/src/fidp_api/routers/exports.py
"""Document export generation and artifact download endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fidp_api.db.audit import log_audit_event
from fidp_api.db.mapping import export_to_row, row_to_result
from fidp_api.db.models import ArtifactRow, CorrectionRow, DocumentRow, ExportRow, ResultRow
from fidp_api.dependencies import (
    get_current_user_profile,
    get_db,
    get_storage,
    get_tenant_scope,
    tenant_filter,
)
from fidp_api.pipeline.export import export_document_result
from fidp_api.storage import Storage
from fidp_contracts.artifacts import ArtifactKind
from fidp_contracts.audit import AuditEventKind
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.doctypes.export import (
    ExportRecord,
    ExportRequest,
    ExportStatus,
)
from fidp_contracts.settings import UserProfile
from sqlalchemy import select
from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1", tags=["exports"])


@router.post(
    "/documents/{document_id}/export",
    response_model=ExportRecord,
    status_code=status.HTTP_201_CREATED,
)
def create_export(
    document_id: str,
    req: ExportRequest,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[Storage, Depends(get_storage)],
    user: Annotated[UserProfile, Depends(get_current_user_profile)],
) -> ExportRecord:
    user_id, org_id = get_tenant_scope(user)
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

    # Retrieve requested or current result
    res_q = select(ResultRow).where(ResultRow.document_id == document_id)
    if req.result_version is not None:
        res_q = res_q.where(ResultRow.version == req.result_version)
    elif doc_row.current_result_id:
        res_q = res_q.where(ResultRow.result_id == doc_row.current_result_id)
    else:
        res_q = res_q.order_by(ResultRow.version.desc())

    res_row = db.execute(res_q).scalars().first()
    if not res_row:
        raise HTTPException(status_code=404, detail="No extraction result found to export.")

    correction_rows = (
        db.execute(
            select(CorrectionRow)
            .join(ResultRow, CorrectionRow.result_id == ResultRow.result_id)
            .where(
                ResultRow.document_id == document_id,
                ResultRow.version <= res_row.version,
            )
            .order_by(CorrectionRow.at.asc())
        )
        .scalars()
        .all()
    )
    res_envelope = row_to_result(res_row, list(correction_rows))
    doc_type = DocumentType(res_row.document_type)

    export_id = new_id("exp")
    now = utcnow()

    try:
        content_bytes, mime_type, ext = export_document_result(
            result=res_envelope,
            doc_type=doc_type,
            fmt=req.format,
            mapping=req.mapping,
            include_provenance=req.include_provenance,
            profile=req.profile,
        )

        storage_uri = storage.put(user_id=user_id, content=content_bytes, ext=ext)

        artifact_id = new_id("art")
        art_row = ArtifactRow(
            artifact_id=artifact_id,
            document_id=document_id,
            run_id=res_row.run_id,
            kind=ArtifactKind.EXPORT.value,
            storage_uri=storage_uri,
            sha256="",
            size_bytes=len(content_bytes),
            content_type=mime_type,
            created_at=now,
            meta={
                "export_id": export_id,
                "format": req.format.value,
                "profile": req.profile.value,
            },
        )
        db.add(art_row)

        export_rec = ExportRecord(
            export_id=export_id,
            document_id=document_id,
            result_id=res_row.result_id,
            result_version=res_row.version,
            format=req.format,
            status=ExportStatus.SUCCEEDED,
            artifact_id=artifact_id,
            requested_by=user_id,
            created_at=now,
            finished_at=now,
        )
        db.add(export_to_row(export_rec, req))

        log_audit_event(
            db,
            user_id,
            AuditEventKind.EXPORT,
            document_id=document_id,
            details={
                "export_id": export_id,
                "format": req.format.value,
                "profile": req.profile.value,
                "result_version": res_row.version,
            },
        )
        db.commit()
        return export_rec

    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to generate export: {exc}") from exc


@router.get("/exports/{export_id}/download")
def download_export(
    export_id: str,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[Storage, Depends(get_storage)],
    user: Annotated[UserProfile, Depends(get_current_user_profile)],
) -> Response:
    user_id, org_id = get_tenant_scope(user)
    stmt = (
        select(ExportRow, ArtifactRow, DocumentRow)
        .join(DocumentRow, ExportRow.document_id == DocumentRow.document_id)
        .join(ArtifactRow, ExportRow.artifact_id == ArtifactRow.artifact_id)
        .where(
            ExportRow.export_id == export_id,
            tenant_filter(DocumentRow, user_id, org_id),
            DocumentRow.deleted_at.is_(None),
        )
    )
    result = db.execute(stmt).first()
    if not result:
        raise HTTPException(status_code=404, detail="Export artifact not found.")

    exp_row, art_row, doc_row = result
    data = storage.get(art_row.storage_uri)

    base_name = doc_row.filename.rsplit(".", 1)[0]
    filename = f"{base_name}_v{exp_row.result_version}.{exp_row.format}"

    return Response(
        content=data,
        media_type=art_row.content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
