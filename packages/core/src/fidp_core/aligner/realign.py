# FILE: packages/core/src/fidp_core/aligner/realign.py
"""Local re-alignment after an edit, and manual links. Search order: row -> page -> document."""

import re

from fidp_contracts.alignment import (
    AlignerConfig,
    ArrayBinding,
    FieldBinding,
    LayoutProfile,
    ManualLinkRequest,
    RealignRequest,
    RealignResponse,
)
from fidp_contracts.layout import LayoutIndex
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


def _prev_rect(view: LayoutView, link: Link | None):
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
    hit = _find_array_field(profile, req.pointer)

    if hit:
        binding, fb = hit
        table = view.table(binding.table_kind)
        rows = [r for r in (table.rows if table else []) if r.kind in binding.row_kinds]
        # 1) the row this field already belongs to
        row = view.row_by_id.get(prev.anchor_id) if prev and prev.anchor_id else None
        if (
            row
            and fb.role in row.cells
            and cell_score(fb, req.value, row.cells[fb.role].text, cfg)
            >= (cfg.exact_text if fb.type in ("text", "id") else 1.0)
        ):
            c = row.cells[fb.role]
            return RealignResponse(
                pointer=req.pointer,
                scope="row",
                candidates_considered=1,
                link=Link(
                    node_id=node_id,
                    status=LinkStatus.EXACT,
                    confidence=0.97,
                    spans=view.spans_for(c.word_ids),
                    anchor_id=row.id,
                ),
            )
        # 2) same-role cells elsewhere, nearest first
        hits = []
        for r in rows:
            c = r.cells.get(fb.role)
            if c is None:
                continue
            s = cell_score(fb, req.value, c.text, cfg)
            if s >= (cfg.exact_text if fb.type in ("text", "id") else 1.0):
                d = (
                    0.0
                    if not near
                    else abs(r.page - near[0]) * 10_000
                    + abs((r.bbox[1] + r.bbox[3]) / 2 - (near[1][1] + near[1][3]) / 2)
                )
                hits.append((d, r, c))
        hits.sort(key=lambda t: t[0])
        if hits:
            d, r, c = hits[0]
            scope = "page" if near and r.page == near[0] else "document"
            if len(hits) > 1 and hits[1][0] - d < 1e-6:
                cands = [
                    Candidate(spans=view.spans_for(cc.word_ids))
                    for _, _, cc in hits[: cfg.max_ambiguous_candidates]
                ]
                return RealignResponse(
                    pointer=req.pointer,
                    scope=scope,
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
                scope=scope,
                candidates_considered=len(hits),
                link=Link(
                    node_id=node_id,
                    status=LinkStatus.EXACT if len(hits) == 1 else LinkStatus.FUZZY,
                    confidence=0.9 if len(hits) == 1 else 0.7,
                    spans=view.spans_for(c.word_ids),
                    anchor_id=r.id,
                    note=None if len(hits) == 1 else f"{len(hits)} matching cells; nearest chosen",
                ),
            )
        # 3) nothing matches: keep pointing at the old cell so the reviewer can compare
        if row and fb.role in row.cells:
            c = row.cells[fb.role]
            return RealignResponse(
                pointer=req.pointer,
                scope="row",
                candidates_considered=0,
                link=Link(
                    node_id=node_id,
                    status=LinkStatus.FUZZY,
                    confidence=0.3,
                    spans=view.spans_for(c.word_ids),
                    anchor_id=row.id,
                    note=f"value differs: pdf={c.text!r}",
                ),
            )
        return RealignResponse(
            pointer=req.pointer,
            scope="none",
            link=Link(
                node_id=node_id, status=LinkStatus.UNLINKED, note="value not found in layout"
            ),
        )

    binding = next((s for s in profile.scalars if s.pointer == req.pointer), None)
    if binding is None or binding.derived:
        return RealignResponse(
            pointer=req.pointer,
            scope="none",
            link=Link(
                node_id=node_id,
                status=LinkStatus.DERIVED if binding else LinkStatus.UNLINKED,
                method="derived" if binding else "aligner",
                note="not aligned (derived or unbound pointer)",
            ),
        )
    r = align_scalar(view, binding, req.value, cfg, prefer_near=near)
    link = scalar_link(view, node_id, r, {}, req.pointer)
    scope = (
        "none"
        if link.status == LinkStatus.UNLINKED
        else ("page" if near and link.spans and link.spans[0].page == near[0] else "document")
    )
    return RealignResponse(
        pointer=req.pointer, scope=scope, link=link, candidates_considered=len(r.candidates) or 1
    )


def make_manual_link(layout: LayoutIndex, req: ManualLinkRequest, node_id: str) -> Link:
    """User drag-selected words and assigned them to a field. Highest priority; never overwritten."""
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
