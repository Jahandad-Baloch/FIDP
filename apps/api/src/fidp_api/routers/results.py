# File: apps/api/src/fidp_api/routers/results.py
"""Extraction result retrieval and layout slice streaming."""

import gzip
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fidp_contracts.artifacts import ArtifactKind
from fidp_contracts.doctypes.registry import AnyResult
from fidp_contracts.layout import LayoutIndex
from fidp_contracts.views import LayoutPageSlice, SaveResultRequest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.mapping import row_to_result
from ..db.models import ArtifactRow, CorrectionRow, DocumentRow, ResultRow
from ..db.repositories import ArtifactRepository, ResultRepository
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
    curr = repo.get_current(user_id, document_id)
    if not curr or curr.version != req.base_version:
        raise HTTPException(status_code=409, detail="Version conflict. Please reload.")

    # TODO Construct new version with incremented version counter and append corrections
    # ...
