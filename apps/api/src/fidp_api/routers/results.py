# File: apps/api/src/fidp_api/routers/results.py
"""Extraction result retrieval and layout slice streaming."""

import gzip
import logging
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
from fidp_contracts.results import Correction
from fidp_contracts.settings import HitlPolicy
from fidp_contracts.views import LayoutPageSlice, SaveResultRequest
from fidp_core.aligner.realign import make_manual_link, realign
from fidp_core.doctypes import get_profile
from fidp_core.review import compute_review_items, summarize
from fidp_core.validation import validate_bank_statement, validate_invoice
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db.mapping import row_to_result
from ..db.models import ArtifactRow, CorrectionRow, DocumentRow, ResultRow
from ..db.repositories import ArtifactRepository, DocumentRepository, ResultRepository
from ..dependencies import get_current_user_id, get_db, get_storage
from ..storage import Storage

logger = logging.getLogger("fidp_results")

router = APIRouter(prefix="/api/v1", tags=["results"])


def _version_conflict(server_version: int | None, message: str) -> HTTPException:
    """A true optimistic-concurrency conflict, with the authoritative server version."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "version_conflict",
            "message": message,
            "server_version": server_version,
        },
    )


def _schema_invalid(doc_type: DocumentType, exc: ValidationError) -> HTTPException:
    """The edited payload violates the extraction schema — this is NOT a version conflict."""
    issues = []
    for e in exc.errors(include_url=False, include_context=False, include_input=False):
        loc = e.get("loc", ())
        issues.append(
            {
                "path": "/" + "/".join(str(p) for p in loc),
                "message": e.get("msg", "Invalid value"),
                "type": e.get("type", "value_error"),
            }
        )
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={
            "code": "schema_invalid",
            "message": f"Edited JSON does not match the {doc_type.value} schema.",
            "errors": issues,
        },
    )


def _max_version(db: Session, document_id: str) -> int:
    """Highest persisted result version, independent of the document pointer."""
    return int(
        db.execute(
            select(func.coalesce(func.max(ResultRow.version), 0)).where(
                ResultRow.document_id == document_id
            )
        ).scalar_one()
    )


def _unpersisted_corrections(
    db: Session, document_id: str, corrections: list[Correction]
) -> list[Correction]:
    candidate_ids = [c.id for c in corrections]
    if not candidate_ids:
        return []
    existing_ids = set(
        db.execute(select(CorrectionRow.id).where(CorrectionRow.id.in_(candidate_ids)))
        .scalars()
        .all()
    )
    fresh: list[Correction] = []
    seen: set[str] = set()
    for c in corrections:
        if c.id in existing_ids or c.id in seen:
            continue
        seen.add(c.id)
        fresh.append(c)
    return fresh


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
        raise HTTPException(status_code=404, detail="Layout artifact record not found.")

    try:
        raw_bytes = storage.get(art.storage_uri)
    except FileNotFoundError:
        raise HTTPException(
            status_code=404, detail="Layout artifact file missing from storage."
        ) from None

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
        raise HTTPException(status_code=404, detail="Artifact record not found.")
    try:
        data = storage.get(art.storage_uri)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Artifact file missing from storage.") from None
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

    # 1. Optimistic concurrency check against the base version.
    curr = repo.get_current(user_id, document_id)
    if curr is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "no_current_result",
                "message": "No extraction result exists yet to revise.",
            },
        )
    if curr.version != req.base_version:
        raise _version_conflict(
            curr.version,
            "Version conflict. The document was modified by another user or run.",
        )

    # 2. Allocate the next version from the stored maximum so a lagging document
    #    pointer can never collide with the (document_id, version) unique index.
    new_version = max(curr.version, _max_version(db, document_id)) + 1
    new_corrections = _unpersisted_corrections(db, document_id, req.corrections)
    new_res_id = new_id("res")
    now = utcnow()

    # 3. Validate the edited payload against the document schema.
    #    Schema violations are 422 — never 409 — so the client does not
    #    mistake an invalid edit for a concurrent-modification conflict.
    try:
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
                corrections=new_corrections,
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
                corrections=new_corrections,
                approval=curr.approval,
            )
    except ValidationError as exc:
        raise _schema_invalid(curr.document_type, exc) from exc

    # 4. Persist the new version and update the document pointer atomically.
    try:
        saved = repo.create_version(user_id, new_result)

        review_items = compute_review_items(saved, HitlPolicy())
        review_summary = summarize(review_items)

        curr_doc = doc_repo.get_by_id(user_id, document_id)
        curr_status = curr_doc.status if curr_doc else DocumentStatus.NEEDS_REVIEW
        if curr_status == DocumentStatus.APPROVED:
            target_status = DocumentStatus.APPROVED
        elif review_summary.pending > 0:
            target_status = DocumentStatus.NEEDS_REVIEW
        else:
            target_status = DocumentStatus.IN_REVIEW

        doc_repo.update_status(
            user_id=user_id,
            document_id=document_id,
            new_status=target_status,
            result_id=saved.result_id,
            result_version=saved.version,
            review_summary=review_summary,
            now=now,
        )
        db.commit()
        return saved
    except IntegrityError as err:
        db.rollback()
        logger.warning("Result save integrity error for %s: %s", document_id, err)
        fresh = repo.get_current(user_id, document_id)
        max_after = _max_version(db, document_id)
        if max_after > req.base_version:
            raise _version_conflict(
                fresh.version if fresh else max_after,
                "Version conflict. Another user or worker committed a concurrent edit.",
            ) from err
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "save_rejected",
                "message": (
                    "The save collided with records already stored for this document. "
                    "Reload the latest version and retry."
                ),
                "server_version": fresh.version if fresh else None,
            },
        ) from err
    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "illegal_transition", "message": str(exc)},
        ) from exc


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

    doc_type = DocumentType(
        doc_row.requested_type
        if doc_row.requested_type != "auto"
        else (doc_row.detected_type or {}).get("type", "bank_statement")
    )
    profile = get_profile(doc_type)
    node_id = req.prev_link.node_id if req.prev_link and req.prev_link.node_id else new_node_id()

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
