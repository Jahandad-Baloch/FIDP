# File: apps/api/src/fidp_api/routers/results.py
"""Extraction result retrieval and layout slice streaming."""

import gzip
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fidp_contracts.alignment import (
    ManualLinkRequest,
    RealignRequest,
    RealignResponse,
)
from fidp_contracts.artifacts import ArtifactKind
from fidp_contracts.common import new_id, new_node_id, utcnow
from fidp_contracts.doctypes import DocumentType
from fidp_contracts.doctypes.bank_statement import BankStatementExtraction, BankStatementResult
from fidp_contracts.doctypes.invoice import InvoiceExtraction, InvoiceResult
from fidp_contracts.doctypes.registry import AnyResult
from fidp_contracts.documents import DocumentStatus
from fidp_contracts.layout import LayoutIndex
from fidp_contracts.provenance import Link
from fidp_contracts.settings import HitlPolicy
from fidp_contracts.views import LayoutPageSlice, SaveResultRequest
from fidp_core.aligner.realign import make_manual_link, realign
from fidp_core.doctypes import get_profile
from fidp_core.review import compute_review_items, summarize
from fidp_core.validation import validate_bank_statement, validate_invoice
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.mapping import row_to_result
from ..db.models import ArtifactRow, CorrectionRow, DocumentRow, ResultRow
from ..db.repositories import ArtifactRepository, DocumentRepository, ResultRepository
from ..dependencies import get_current_user_id, get_db, get_storage
from ..storage import Storage

router = APIRouter(prefix="/api/v1", tags=["results"])


@router.get("/documents/{document_id}/result", response_model=AnyResult)
def get_document_result(
    document_id: str,
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
    version: int | None = None,
) -> Any:
    doc_row = (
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
    if not doc_row:
        raise HTTPException(status_code=404, detail="Document not found.")

    q = select(ResultRow).where(ResultRow.document_id == document_id)
    if version is not None:
        q = q.where(ResultRow.version == version)
    elif doc_row.current_result_id:
        q = q.where(ResultRow.result_id == doc_row.current_result_id)
    else:
        q = q.order_by(ResultRow.version.desc())

    res_row = db.execute(q).scalars().first()
    if not res_row:
        raise HTTPException(status_code=404, detail="No result found for document.")

    corrections = (
        db.execute(select(CorrectionRow).where(CorrectionRow.result_id == res_row.result_id))
        .scalars()
        .all()
    )
    return row_to_result(res_row, list(corrections))


@router.get("/artifacts/{artifact_id}/layout", response_model=LayoutPageSlice)
def get_layout_page_slice(
    artifact_id: str,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[Storage, Depends(get_storage)],
    user_id: Annotated[str, Depends(get_current_user_id)],
    page: int = Query(1, ge=1),
) -> Response:
    art_stmt = (
        select(ArtifactRow)
        .join(DocumentRow, ArtifactRow.document_id == DocumentRow.document_id)
        .where(
            ArtifactRow.artifact_id == artifact_id,
            DocumentRow.user_id == user_id,
            ArtifactRow.kind == ArtifactKind.LAYOUT_INDEX.value,
        )
    )
    art = db.execute(art_stmt).scalars().first()
    if not art:
        raise HTTPException(status_code=404, detail="Layout artifact not found.")

    raw_bytes = storage.get(art.storage_uri)
    layout = LayoutIndex.model_validate_json(raw_bytes)

    matching_page = next((p for p in layout.pages if p.page == page), None)
    if not matching_page:
        raise HTTPException(status_code=404, detail=f"Page {page} not found in layout.")

    words = [w for w in layout.words if w.page == page]
    lines = [ln for ln in layout.lines if ln.page == page]
    line_ids = {ln.id for ln in lines}
    segments = [s for s in layout.segments if s.line in line_ids]
    tables = [
        t.model_copy(update={"rows": [r for r in t.rows if r.page == page]})
        for t in layout.tables
        if page in t.pages
    ]
    key_values = [kv for kv in layout.key_values if kv.page == page]

    slice_obj = LayoutPageSlice(
        artifact_id=artifact_id,
        page=matching_page,
        words=words,
        lines=lines,
        segments=segments,
        tables=tables,
        key_values=key_values,
    )

    compressed = gzip.compress(slice_obj.model_dump_json(by_alias=True).encode("utf-8"))
    return Response(
        content=compressed,
        media_type="application/json",
        headers={"Content-Encoding": "gzip"},
    )


@router.get("/artifacts/{artifact_id}/file")
def get_artifact_file(
    artifact_id: str,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[Storage, Depends(get_storage)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> Response:
    repo = ArtifactRepository(db)
    art = repo.get_artifact(user_id, artifact_id)
    if not art:
        raise HTTPException(status_code=404, detail="Artifact not found.")
    data = storage.get(art.storage_uri)
    return Response(content=data, media_type=art.content_type)


@router.post("/documents/{document_id}/result", response_model=AnyResult)
def save_document_result(
    document_id: str,
    req: SaveResultRequest,
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> Any:
    repo = ResultRepository(db)
    doc_repo = DocumentRepository(db)

    curr = repo.get_current(user_id, document_id)
    if not curr or curr.version != req.base_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Version conflict. The document was modified by another user or run.",
        )

    new_version = curr.version + 1
    new_res_id = new_id("res")
    now = utcnow()

    # Create new result envelope preserving document type
    if curr.document_type == DocumentType.BANK_STATEMENT:
        parsed_extraction = BankStatementExtraction.model_validate(req.extraction)
        val_report = validate_bank_statement(parsed_extraction)
        new_result: AnyResult = BankStatementResult(
            result_id=new_res_id,
            document_id=document_id,
            run_id=curr.run_id,
            version=new_version,
            parent_version=curr.version,
            schema_version=curr.schema_version,
            created_at=now,
            created_by=user_id,
            document_info=curr.document_info,
            extraction=parsed_extraction,
            validation=val_report,
            field_meta=req.field_meta or curr.field_meta,
            node_ids=req.node_ids or curr.node_ids,
            provenance=req.provenance or curr.provenance,
            corrections=req.corrections,
            approval=curr.approval,
        )
    else:
        parsed_inv = InvoiceExtraction.model_validate(req.extraction)
        val_report = validate_invoice(parsed_inv)
        new_result = InvoiceResult(
            result_id=new_res_id,
            document_id=document_id,
            run_id=curr.run_id,
            version=new_version,
            parent_version=curr.version,
            schema_version=curr.schema_version,
            created_at=now,
            created_by=user_id,
            document_info=curr.document_info,
            extraction=parsed_inv,
            validation=val_report,
            field_meta=req.field_meta or curr.field_meta,
            node_ids=req.node_ids or curr.node_ids,
            provenance=req.provenance or curr.provenance,
            corrections=req.corrections,
            approval=curr.approval,
        )

    # Persist through repository
    saved = repo.create_version(user_id, new_result)

    # Recompute review summary and update document pointer
    review_items = compute_review_items(saved, HitlPolicy())
    review_summary = summarize(review_items)

    doc_repo.update_status(
        user_id=user_id,
        document_id=document_id,
        new_status=DocumentStatus.NEEDS_REVIEW
        if review_summary.pending > 0
        else DocumentStatus.IN_REVIEW,
        result_id=saved.result_id,
        result_version=saved.version,
        review_summary=review_summary,
        now=now,
    )
    db.commit()
    return saved


@router.post("/documents/{document_id}/realign", response_model=RealignResponse)
def realign_field(
    document_id: str,
    req: RealignRequest,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[Storage, Depends(get_storage)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> RealignResponse:
    """Execute targeted local re-alignment after a reviewer edits an extraction field."""
    doc_row = (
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
    if not doc_row:
        raise HTTPException(status_code=404, detail="Document not found.")

    # 1. Fetch layout artifact
    art_stmt = (
        select(ArtifactRow)
        .where(
            ArtifactRow.document_id == document_id,
            ArtifactRow.kind == ArtifactKind.LAYOUT_INDEX.value,
        )
        .order_by(ArtifactRow.created_at.desc())
    )
    layout_art = db.execute(art_stmt).scalars().first()
    if not layout_art:
        raise HTTPException(status_code=404, detail="Layout index artifact not found.")

    layout_bytes = storage.get(layout_art.storage_uri)
    layout = LayoutIndex.model_validate_json(layout_bytes)

    # 2. Resolve document type profile & node_id
    doc_type = DocumentType(
        doc_row.requested_type
        if doc_row.requested_type != "auto"
        else (doc_row.detected_type or {}).get("type", "bank_statement")
    )
    profile = get_profile(doc_type)
    node_id = req.prev_link.node_id if req.prev_link and req.prev_link.node_id else new_node_id()

    # 3. Call core realignment algorithm
    return realign(layout, profile, req, node_id)


@router.post("/documents/{document_id}/manual-link", response_model=Link)
def manual_link_field(
    document_id: str,
    req: ManualLinkRequest,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[Storage, Depends(get_storage)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> Link:
    """Manually link arbitrary word tokens from the PDF canvas to a JSON pointer."""
    doc_row = (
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
    if not doc_row:
        raise HTTPException(status_code=404, detail="Document not found.")

    art_stmt = (
        select(ArtifactRow)
        .where(
            ArtifactRow.document_id == document_id,
            ArtifactRow.kind == ArtifactKind.LAYOUT_INDEX.value,
        )
        .order_by(ArtifactRow.created_at.desc())
    )
    layout_art = db.execute(art_stmt).scalars().first()
    if not layout_art:
        raise HTTPException(status_code=404, detail="Layout index artifact not found.")

    layout_bytes = storage.get(layout_art.storage_uri)
    layout = LayoutIndex.model_validate_json(layout_bytes)

    node_id = new_node_id()
    return make_manual_link(layout, req, node_id)
