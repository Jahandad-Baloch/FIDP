# FILE: packages/core/src/fidp_core/aligner/scalars.py
"""Scalar alignment: find where a single value (balance, name, date, id) is printed.
Scored by match quality x context (label proximity, region), with explicit ambiguity handling."""

import re
from dataclasses import dataclass, field
from typing import Any

from fidp_contracts.alignment import AlignerConfig, ScalarBinding
from fidp_contracts.layout import WordRegion
from fidp_contracts.provenance import LinkStatus

from .forms import (
    amounts_equal,
    date_match,
    domain_text_similarity,
    has_mask,
    id_similarity,
    norm_text,
    parse_partial_date,
    text_similarity,
    to_date,
    to_decimal,
)
from .view import LayoutView


@dataclass
class Cand:
    word_ids: list[str]
    page: int
    line_idx: int
    x0: float
    quality: float
    origin: str  # scan | kv | kv_mismatch
    context: float = 0.8
    note: str | None = None
    score: float = 0.0
    bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)


@dataclass
class ScalarResult:
    status: LinkStatus
    confidence: float | None
    word_ids: list[str] = field(default_factory=list)
    candidates: list[list[str]] = field(default_factory=list)
    note: str | None = None


def _label_lines(view: LayoutView, patterns: list[str]) -> list[tuple[int, int]]:
    if not patterns:
        return []
    rx = [re.compile(p) for p in patterns]
    return [
        (ln.page, ln.idx)
        for ln in view.layout.lines
        if ln.region != WordRegion.FURNITURE and any(r.search(norm_text(ln.text)) for r in rx)
    ]


def _context(
    binding: ScalarBinding,
    label_lines: list[tuple[int, int]],
    page: int,
    idx: int,
) -> float:
    if not binding.label_patterns:
        return 0.8
    for p, i in label_lines:
        if p == page and i == idx:
            return 1.0
    for p, i in label_lines:
        if p == page and 0 < idx - i <= 2:
            return 0.9
    return 0.4


def _make(
    view: LayoutView,
    wids: list[str],
    quality: float,
    origin: str,
    binding: ScalarBinding,
    label_lines: list[tuple[int, int]],
    note: str | None = None,
) -> Cand:
    ws = [view.word[i] for i in wids]
    c = Cand(
        wids,
        ws[0].page,
        view.line_idx(ws[0]),
        ws[0].bbox[0],
        quality,
        origin,
        _context(binding, label_lines, ws[0].page, view.line_idx(ws[0])),
        note,
        bbox=(
            min(w.bbox[0] for w in ws),
            min(w.bbox[1] for w in ws),
            max(w.bbox[2] for w in ws),
            max(w.bbox[3] for w in ws),
        ),
    )
    if binding.avoid_table and any(w.region == WordRegion.TABLE for w in ws):
        c.context *= 0.5
    return c


def collect(
    view: LayoutView,
    binding: ScalarBinding,
    value: Any,
    cfg: AlignerConfig,
) -> list[Cand]:
    labels = _label_lines(view, binding.label_patterns)
    out: list[Cand] = []
    t = binding.type
    if t == "amount":
        v = to_decimal(value)
        if v is None:
            return out
        for kv in view.layout.key_values:
            if binding.label_patterns and any(
                re.search(p, kv.label_norm) for p in binding.label_patterns
            ):
                pdf = to_decimal(kv.value)
                if pdf is not None and amounts_equal(pdf, v, cfg.amount):
                    out.append(_make(view, kv.value_word_ids, 1.0, "kv", binding, labels))
                else:
                    out.append(
                        _make(
                            view,
                            kv.value_word_ids,
                            0.45,
                            "kv_mismatch",
                            binding,
                            labels,
                            f"value differs: pdf={kv.value}",
                        )
                    )
        for w in view.amount_index().get(abs(v), []):
            if w.region not in (WordRegion.FURNITURE, WordRegion.TABLE_HEADER):
                out.append(_make(view, [w.id], 1.0, "scan", binding, labels))
    elif t == "date":
        d = to_date(value)
        seen: set[tuple[str, ...]] = set()

        def add(wids: list[str], full: bool) -> None:
            key = tuple(wids)
            if key in seen:
                return
            seen.add(key)
            out.append(
                _make(
                    view,
                    wids,
                    1.0 if full else 0.7,
                    "scan",
                    binding,
                    labels,
                    None if full else "year not printed",
                )
            )

        for ln in view.layout.lines:
            if ln.region in (WordRegion.FURNITURE, WordRegion.TABLE_HEADER):
                continue
            ws = [view.word[i] for i in ln.word_ids]
            for a in range(len(ws)):
                for b in range(a + 1, min(a + 4, len(ws)) + 1):
                    ok, full = date_match(
                        parse_partial_date(" ".join(w.text for w in ws[a:b]), cfg.date), d
                    )
                    if ok and (full or binding.allow_partial):
                        add([w.id for w in ws[a:b]], full)

        # Standalone printed dates, scanned exactly once.
        for w in view.layout.words:
            if w.region in (WordRegion.FURNITURE, WordRegion.TABLE_HEADER):
                continue
            ok, full = date_match(parse_partial_date(w.text, cfg.date), d)
            if ok and (full or binding.allow_partial):
                add([w.id], full)

        out = _drop_subsets(out)

    else:  # text | id
        target = str(value)
        n = max(1, len(norm_text(target).split()))
        is_masked_id = t == "id" and has_mask(target)
        min_size = 1 if t == "id" else max(1, n - 1)  # was: 1 if is_masked_id else max(1, n-1)
        max_size = max(n + 1, 5) if is_masked_id else (n + 1)

        sim = id_similarity if t == "id" else text_similarity
        for seg in view.layout.segments:
            ln = view.line[seg.line]
            if ln.region in (WordRegion.FURNITURE, WordRegion.TABLE_HEADER):
                continue
            ws = [view.word[i] for i in seg.word_ids]
            best: tuple[float, int, int, str | None] = (0.0, 0, 0, None)
            for size in range(min_size, min(max_size, len(ws)) + 1):
                for a in range(0, len(ws) - size + 1):
                    phrase = " ".join(w.text for w in ws[a : a + size])
                    s = sim(target, phrase)
                    note: str | None = None
                    if t == "text" and size == 1:
                        dom_s = domain_text_similarity(target, ws[a].text)
                        if dom_s is not None and dom_s > s:
                            s = dom_s
                            note = "matched domain in URL"
                    if s > best[0] + 1e-9 or (
                        is_masked_id and s >= 1.0 - 1e-9 and s >= best[0] - 1e-9
                    ):
                        best = (s, a, a + size, note)
            if best[0] >= cfg.scalar_min:
                out.append(
                    _make(
                        view,
                        [w.id for w in ws[best[1] : best[2]]],
                        best[0],
                        "scan",
                        binding,
                        labels,
                        note=best[3],
                    )
                )
    return out


def _drop_subsets(cands: list[Cand]) -> list[Cand]:
    keep = []
    for c in cands:
        s = set(c.word_ids)
        if not any(o is not c and s < set(o.word_ids) and o.quality >= c.quality for o in cands):
            keep.append(c)
    return keep


def _dist(c: Cand, near: tuple[int, tuple[float, float, float, float]]) -> float:
    page, rect = near
    cy, ny = (c.bbox[1] + c.bbox[3]) / 2, (rect[1] + rect[3]) / 2
    return abs(c.page - page) * 10_000 + abs(cy - ny)


def align_scalar(
    view: LayoutView,
    binding: ScalarBinding,
    value: Any,
    cfg: AlignerConfig,
    evidence_lines: set[str] | None = None,
    prefer_near: tuple[int, tuple[float, float, float, float]] | None = None,
) -> ScalarResult:
    cands = collect(view, binding, value, cfg)
    cands = [c for c in cands if c.quality >= cfg.scalar_min or c.origin == "kv_mismatch"]
    if not cands:
        return ScalarResult(LinkStatus.UNLINKED, None, note="value not found in layout")
    for c in cands:
        c.score = c.quality * (0.5 + 0.5 * c.context)
        if evidence_lines and view.word[c.word_ids[0]].line in evidence_lines:
            c.score = min(1.0, c.score + cfg.weights.evidence_boost)
    cands.sort(key=lambda c: (-c.score, c.page, c.line_idx, c.x0))
    top = cands[0]
    near = [
        c
        for c in cands
        if top.score - c.score <= cfg.ambiguity_margin and c.word_ids != top.word_ids
    ]
    near = [top, *near]

    if len(near) > 1 and binding.repeat_policy == "ambiguous" and prefer_near is None:
        return ScalarResult(
            LinkStatus.AMBIGUOUS,
            None,
            candidates=[c.word_ids for c in near[: cfg.max_ambiguous_candidates]],
            note=f"{len(near)} equally plausible locations",
        )
    if prefer_near is not None:
        anchor = prefer_near
        chosen = min(near, key=lambda c: _dist(c, anchor))
    else:
        chosen = min(near, key=lambda c: (c.page, c.line_idx, c.x0))
    exact = chosen.origin in ("kv", "scan") and chosen.quality >= cfg.exact_text
    # Using c.score for ranking/disambiguation, but report exact quality (1.0)
    # when an exact match has valid context (>= 0.8) so scalars are not
    # penalized below strict HITL thresholds (e.g. 95%).
    confidence = (
        round(min(1.0, chosen.quality), 4)
        if (exact and chosen.context >= 0.8)
        else round(min(0.99, chosen.score), 4)
    )
    return ScalarResult(
        LinkStatus.EXACT if exact else LinkStatus.FUZZY,
        confidence,
        chosen.word_ids,
        note=chosen.note,
    )
