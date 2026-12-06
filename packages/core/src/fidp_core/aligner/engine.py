# FILE: packages/core/src/fidp_core/aligner/engine.py
"""Orchestrates alignment: LayoutIndex + extraction JSON (+ evidence) -> ProvenanceMap + report."""

import time
from dataclasses import dataclass
from typing import Any

from fidp_contracts.alignment import AlignerConfig, AlignmentReport, FieldTypeStats, LayoutProfile
from fidp_contracts.common import NodeId, new_node_id
from fidp_contracts.layout import LayoutIndex
from fidp_contracts.provenance import Candidate, Link, LinkStatus, ProvenanceMap, Span
from fidp_contracts.results import FieldMeta, FieldSource

from ..pointers import get_ptr, iter_leaves
from .rows import align_array
from .scalars import ScalarResult, align_scalar
from .view import LayoutView

LINKED = {LinkStatus.EXACT, LinkStatus.FUZZY, LinkStatus.MANUAL, LinkStatus.DERIVED}


@dataclass
class AlignmentOutput:
    provenance: ProvenanceMap
    node_ids: dict[str, str]
    report: AlignmentReport


def _evidence_for(evidence: dict[str, list[str]], pointer: str) -> set[str]:
    return set(evidence.get(pointer, []))


def _spans(view: LayoutView, word_ids: list[str]) -> list[Span]:
    return view.spans_for(word_ids) if word_ids else []


def _agg_conf(vals: list[float | None]) -> float | None:
    v = [x for x in vals if x is not None]
    return round(sum(v) / len(v), 4) if v else None


# ---- main entry
def align_document(
    layout: LayoutIndex,
    extraction: dict[str, Any],
    profile: LayoutProfile,
    cfg: AlignerConfig | None = None,
    evidence: dict[str, list[str]] | None = None,
    existing_node_ids: dict[str, str] | None = None,
) -> AlignmentOutput:
    cfg, evidence = cfg or AlignerConfig(), evidence or {}
    t0 = time.perf_counter()
    view = LayoutView(layout, cfg)
    node_ids = dict(existing_node_ids or {})

    def nid(pointer: str) -> str:
        return node_ids.setdefault(pointer, new_node_id())

    links: dict[str, Link] = {}
    ptype: dict[str, str] = {}  # pointer -> field type (for report)
    unmatched_items: list[str] = []
    missing_rows: list[str] = []
    n_items = n_matched = 0
    timings: dict[str, float] = {"setup": (time.perf_counter() - t0) * 1000}

    # ---- arrays
    t1 = time.perf_counter()
    for b in profile.arrays:
        items = get_ptr(extraction, b.pointer) or []
        results, missing = align_array(view, b, items, cfg, evidence)
        missing_rows += missing
        for res in results:
            ip = f"{b.pointer}/{res.index}"
            n_items += 1
            ptype[ip] = "object"
            for f, fr in res.fields.items():
                p = f"{ip}/{f}"
                ptype[p] = b.fields[f].type
                spans = _spans(view, fr.word_ids)
                field_status = fr.status
                # If an exact/fuzzy result has no physical words/spans, coerce to UNLINKED
                if (
                    field_status in (LinkStatus.EXACT, LinkStatus.FUZZY, LinkStatus.MANUAL)
                    and not spans
                ):
                    field_status = LinkStatus.UNLINKED

                links[p] = Link(
                    node_id=nid(p),
                    status=field_status,
                    confidence=fr.confidence if field_status != LinkStatus.UNLINKED else None,
                    spans=spans,
                    anchor_id=res.row.id if res.row else None,
                    note=fr.note,
                    evidence_line_ids=sorted(_evidence_for(evidence, p)),
                )
            if res.row is None:
                unmatched_items.append(ip)
                links[ip] = Link(
                    node_id=nid(ip), status=LinkStatus.UNLINKED, note="no matching row in layout"
                )
                continue
            n_matched += 1
            fr_all = list(res.fields.values())
            clean = all(x.status == LinkStatus.EXACT for x in fr_all)
            row_spans = _spans(view, view.row_word_ids(res.row))
            row_status = LinkStatus.EXACT if clean else LinkStatus.FUZZY
            if not row_spans:
                row_status = LinkStatus.UNLINKED

            links[ip] = Link(
                node_id=nid(ip),
                status=row_status,
                confidence=_agg_conf([x.confidence for x in fr_all]) or round(res.score, 4),
                spans=row_spans,
                anchor_id=res.row.id,
                note=(
                    "identical rows exist; paired by order"
                    if res.twin
                    else "paired out of order"
                    if res.out_of_order
                    else None
                ),
            )
    timings["arrays"] = (time.perf_counter() - t1) * 1000

    # ---- scalars
    t2 = time.perf_counter()
    for s in profile.scalars:
        v = get_ptr(extraction, s.pointer)
        if v is None:
            continue
        ptype[s.pointer] = s.type
        if s.derived:
            links[s.pointer] = Link(
                node_id=nid(s.pointer),
                status=LinkStatus.DERIVED,
                method="derived",
                note="not printed in the document",
            )
            continue
        r = align_scalar(view, s, v, cfg, _evidence_for(evidence, s.pointer))
        links[s.pointer] = scalar_link(view, nid(s.pointer), r, evidence, s.pointer, cfg)
    timings["scalars"] = (time.perf_counter() - t2) * 1000

    prov = ProvenanceMap(links=links).recompute_stats()
    covered = set(links)
    untracked = [p for p in iter_leaves(extraction) if p not in covered]
    timings["total"] = (time.perf_counter() - t0) * 1000
    report = _report(
        links, ptype, n_items, n_matched, unmatched_items, missing_rows, untracked, timings
    )
    return AlignmentOutput(prov, {p: node_ids[p] for p in links}, report)


def scalar_link(
    view: LayoutView,
    node_id: NodeId,
    r: ScalarResult,
    evidence: dict[str, list[str]],
    pointer: str,
    cfg: AlignerConfig,
) -> Link:
    evidence_line_ids = sorted(_evidence_for(evidence, pointer))

    if r.status == LinkStatus.AMBIGUOUS:
        cands = [Candidate(spans=view.spans_for(wids)) for wids in r.candidates]
        cands = [c for c in cands if c.spans]  # prune empty candidate groups
        if len(cands) >= 2:
            return Link(
                node_id=node_id,
                status=LinkStatus.AMBIGUOUS,
                confidence=r.confidence,
                note=r.note,
                evidence_line_ids=evidence_line_ids,
                candidates=cands[: cfg.max_ambiguous_candidates],
            )
        if cands:
            r.status = LinkStatus.FUZZY
            r.word_ids = [w for s in cands[0].spans for w in s.word_ids]
        else:
            r.status = LinkStatus.UNLINKED

    spans = _spans(view, r.word_ids)
    status = r.status
    if status in (LinkStatus.EXACT, LinkStatus.FUZZY, LinkStatus.MANUAL) and not spans:
        status = LinkStatus.UNLINKED

    return Link(
        node_id=node_id,
        status=status,
        confidence=r.confidence if status != LinkStatus.UNLINKED else None,
        spans=spans,
        note=r.note,
        evidence_line_ids=evidence_line_ids,
    )


def _report(
    links: dict[str, Link],
    ptype: dict[str, str],
    n_items: int,
    n_matched: int,
    unmatched: list[str],
    missing: list[str],
    untracked: list[str],
    timings: dict[str, float],
) -> AlignmentReport:
    by_status: dict[str, int] = {}
    by_type: dict[str, FieldTypeStats] = {}
    for p, link in links.items():
        by_status[link.status.value] = by_status.get(link.status.value, 0) + 1
        st = by_type.setdefault(ptype.get(p, "unknown"), FieldTypeStats())
        st.total += 1
        st.linked += link.status in LINKED
        for name in ("exact", "fuzzy", "ambiguous", "derived", "unlinked"):
            if link.status.value == name:
                setattr(st, name, getattr(st, name) + 1)
    total = len(links)
    return AlignmentReport(
        total_nodes=total,
        coverage=round(sum(by_status.get(s.value, 0) for s in LINKED) / total, 4) if total else 0.0,
        by_status=by_status,
        by_field_type=by_type,
        json_items=n_items,
        rows_matched=n_matched,
        unmatched_items=unmatched,
        missing_rows=missing,
        untracked_pointers=untracked,
        timings_ms={k: round(v, 2) for k, v in timings.items()},
    )


def build_field_meta(
    out: AlignmentOutput, existing: dict[str, FieldMeta] | None = None
) -> dict[str, FieldMeta]:
    """FieldMeta for every linked pointer; alignment is one component of the composite confidence."""
    meta: dict[str, FieldMeta] = {}
    for p, link in out.provenance.links.items():
        old = (existing or {}).get(p)
        meta[p] = (
            old
            if old is not None
            else FieldMeta(
                node_id=link.node_id,
                confidence=link.confidence,
                source=FieldSource.DERIVED
                if link.status == LinkStatus.DERIVED
                else FieldSource.LLM,
                confidence_components={"alignment": link.confidence}
                if link.confidence is not None
                else {},
            )
        )
    return meta
