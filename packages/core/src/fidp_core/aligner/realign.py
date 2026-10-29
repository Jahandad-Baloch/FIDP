# FILE: packages/core/src/fidp_core/aligner/realign.py
"""Local re-alignment after an edit, and manual links. Search order: row -> page -> document."""

import re
from typing import Literal

from fidp_contracts.alignment import (
    AlignerConfig,
    ArrayBinding,
    FieldBinding,
    LayoutProfile,
    ManualLinkRequest,
    RealignRequest,
    RealignResponse,
    ScalarBinding,
)
from fidp_contracts.layout import LayoutIndex, TableCell, TableRow
from fidp_contracts.provenance import Candidate, Link, LinkStatus

from .engine import scalar_link
from .rows import cell_score
from .scalars import align_scalar
from .view import LayoutView

_ITEM_FIELD = re.compile(r"^(?P<arr>.*)/(?P<idx>\d+)/(?P<field>[^/]+)$")


def _find_array_field(
    profile: LayoutProfile, pointer: str
) -> tuple[ArrayBinding, FieldBinding] | None:
    m = _ITEM_FIELD.match(pointer)
    if not m:
        return None
    for b in profile.arrays:
        if b.pointer == m["arr"] and m["field"] in b.fields:
            return b, b.fields[m["field"]]
    return None


def _prev_rect(
    view: LayoutView, link: Link | None
) -> tuple[int, tuple[float, float, float, float]] | None:
    if link and link.spans and link.spans[0].rects:
        return link.spans[0].page, link.spans[0].rects[0]
    return None


def realign(
    layout: LayoutIndex,
    profile: LayoutProfile,
    req: RealignRequest,
    node_id: str,
    cfg: AlignerConfig | None = None,
) -> RealignResponse:
    cfg = cfg or AlignerConfig()
    view = LayoutView(layout, cfg)
    prev = req.prev_link
    near = _prev_rect(view, prev)
    array_hit = _find_array_field(profile, req.pointer)

    if array_hit:
        arr_binding, fb = array_hit
        table = view.table(arr_binding.table_kind)
        rows = [r for r in (table.rows if table else []) if r.kind in arr_binding.row_kinds]

        # 1) Row this field already belongs to
        existing_row = view.row_by_id.get(prev.anchor_id) if prev and prev.anchor_id else None
        if existing_row and fb.role in existing_row.cells:
            candidate_cell = existing_row.cells[fb.role]
            if cell_score(fb, req.value, candidate_cell.text, cfg) >= (
                cfg.exact_text if fb.type in ("text", "id") else 1.0
            ):
                return RealignResponse(
                    pointer=req.pointer,
                    scope="row",
                    candidates_considered=1,
                    link=Link(
                        node_id=node_id,
                        status=LinkStatus.EXACT,
                        confidence=0.97,
                        spans=view.spans_for(candidate_cell.word_ids),
                        anchor_id=existing_row.id,
                    ),
                )

        # 2) Search same-role cells in all rows, nearest first
        hits: list[tuple[float, TableRow, TableCell]] = []
        for r_row in rows:
            c = r_row.cells.get(fb.role)
            if c is None:
                continue
            s = cell_score(fb, req.value, c.text, cfg)
            if s >= (cfg.exact_text if fb.type in ("text", "id") else 1.0):
                d = (
                    0.0
                    if not near
                    else abs(r_row.page - near[0]) * 10_000
                    + abs((r_row.bbox[1] + r_row.bbox[3]) / 2 - (near[1][1] + near[1][3]) / 2)
                )
                hits.append((d, r_row, c))

        hits.sort(key=lambda t: t[0])
        if hits:
            d, matched_row, matched_cell = hits[0]
            scope_val: Literal["row", "page", "document", "none"] = (
                "page" if near and matched_row.page == near[0] else "document"
            )
            if len(hits) > 1 and hits[1][0] - d < 1e-6:
                cands = [
                    Candidate(spans=view.spans_for(cc.word_ids))
                    for _, _, cc in hits[: cfg.max_ambiguous_candidates]
                ]
                return RealignResponse(
                    pointer=req.pointer,
                    scope=scope_val,
                    candidates_considered=len(hits),
                    link=Link(
                        node_id=node_id,
                        status=LinkStatus.AMBIGUOUS,
                        candidates=cands,
                        note="several equally near cells",
                    ),
                )
            return RealignResponse(
                pointer=req.pointer,
                scope=scope_val,
                candidates_considered=len(hits),
                link=Link(
                    node_id=node_id,
                    status=LinkStatus.EXACT if len(hits) == 1 else LinkStatus.FUZZY,
                    confidence=0.9 if len(hits) == 1 else 0.7,
                    spans=view.spans_for(matched_cell.word_ids),
                    anchor_id=matched_row.id,
                    note=None if len(hits) == 1 else f"{len(hits)} matching cells; nearest chosen",
                ),
            )

        # 3) Fallback: Keep pointing at old cell with fuzzy status
        if existing_row and fb.role in existing_row.cells:
            fallback_cell = existing_row.cells[fb.role]
            return RealignResponse(
                pointer=req.pointer,
                scope="row",
                candidates_considered=0,
                link=Link(
                    node_id=node_id,
                    status=LinkStatus.FUZZY,
                    confidence=0.3,
                    spans=view.spans_for(fallback_cell.word_ids),
                    anchor_id=existing_row.id,
                    note=f"value differs: pdf={fallback_cell.text!r}",
                ),
            )

        return RealignResponse(
            pointer=req.pointer,
            scope="none",
            link=Link(
                node_id=node_id, status=LinkStatus.UNLINKED, note="value not found in layout"
            ),
        )

    # Scalar realignment
    scalar_binding: ScalarBinding | None = next(
        (s for s in profile.scalars if s.pointer == req.pointer), None
    )
    if scalar_binding is None or scalar_binding.derived:
        return RealignResponse(
            pointer=req.pointer,
            scope="none",
            link=Link(
                node_id=node_id,
                status=LinkStatus.DERIVED if scalar_binding else LinkStatus.UNLINKED,
                method="derived" if scalar_binding else "aligner",
                note="not aligned (derived or unbound pointer)",
            ),
        )

    scalar_res = align_scalar(view, scalar_binding, req.value, cfg, prefer_near=near)
    link = scalar_link(view, node_id, scalar_res, {}, req.pointer, cfg)

    scalar_scope: Literal["row", "page", "document", "none"] = (
        "none"
        if link.status == LinkStatus.UNLINKED
        else ("page" if near and link.spans and link.spans[0].page == near[0] else "document")
    )

    return RealignResponse(
        pointer=req.pointer,
        scope=scalar_scope,
        link=link,
        candidates_considered=len(scalar_res.candidates) or 1,
    )


def make_manual_link(layout: LayoutIndex, req: ManualLinkRequest, node_id: str) -> Link:
    view = LayoutView(layout, AlignerConfig())
    unknown = [w for w in req.word_ids if w not in view.word]
    if unknown:
        raise ValueError(f"unknown word ids: {unknown[:3]}")
    return Link(
        node_id=node_id,
        status=LinkStatus.MANUAL,
        confidence=1.0,
        method="manual",
        spans=view.spans_for(req.word_ids),
    )
