# FILE: packages/core/src/fidp_core/aligner/view.py
"""Read-only, indexed view over a LayoutIndex: id lookups, merged tables, span building."""

import re
from decimal import Decimal
from functools import cached_property

from fidp_contracts.alignment import AlignerConfig
from fidp_contracts.layout import LayoutIndex, LayoutLine, LayoutWord, Table, TableRow
from fidp_contracts.provenance import Span

from .forms import parse_amount

_HAS_DECIMALS = re.compile(r"[.,]\d{2}\)?-?$")


def _round(v: float) -> float:
    return round(float(v), 2)


class LayoutView:
    """Lookup tables built once per alignment call. Never mutates the layout."""

    def __init__(self, layout: LayoutIndex, cfg: AlignerConfig | None = None) -> None:
        self.layout = layout
        self.cfg = cfg or AlignerConfig()
        self.word: dict[str, LayoutWord] = {w.id: w for w in layout.words}
        self.line: dict[str, LayoutLine] = {ln.id: ln for ln in layout.lines}
        self.row_by_id: dict[str, TableRow] = {r.id: r for t in layout.tables for r in t.rows}
        self._order = {w.id: i for i, w in enumerate(layout.words)}

    # ---- tables
    def table(self, kind: str) -> Table | None:
        """The table of `kind`; tables of the same kind (one per page run) are merged."""
        found = [t for t in self.layout.tables if t.kind == kind]
        if not found:
            return None
        if len(found) == 1:
            return found[0]
        return Table(
            id=found[0].id,
            kind=kind,
            pages=sorted({p for t in found for p in t.pages}),
            columns=found[0].columns,
            rows=[r for t in found for r in t.rows],
        )

    def row_word_ids(self, row: TableRow) -> list[str]:
        """Every word on the row's physical lines, in reading order."""
        return [wid for lid in row.line_ids for wid in self.line[lid].word_ids]

    # ---- words and lines
    def line_idx(self, word: LayoutWord) -> int:
        """Index of the word's line within its page."""
        return self.line[word.line].idx

    @cached_property
    def _amounts(self) -> dict[Decimal, list[LayoutWord]]:
        index: dict[Decimal, list[LayoutWord]] = {}
        for w in self.layout.words:
            if not _HAS_DECIMALS.search(w.text):
                continue
            value = parse_amount(w.text, self.cfg.amount)
            if value is not None:
                index.setdefault(abs(value), []).append(w)
        return index

    def amount_index(self) -> dict[Decimal, list[LayoutWord]]:
        """|amount| -> printed money tokens with that magnitude, in reading order."""
        return self._amounts

    # ---- spans
    def spans_for(self, word_ids: list[str]) -> list[Span]:
        """Provenance spans for `word_ids`: one per page, one rect per physical line."""
        by_page: dict[int, dict[str, list[LayoutWord]]] = {}
        for wid in sorted(set(word_ids), key=self._order.__getitem__):
            w = self.word[wid]
            by_page.setdefault(w.page, {}).setdefault(w.line, []).append(w)
        spans: list[Span] = []
        for page, lines in sorted(by_page.items()):
            ordered = sorted(lines.items(), key=lambda kv: self.line[kv[0]].idx)
            spans.append(
                Span(
                    page=page,
                    word_ids=[w.id for _, ws in ordered for w in ws],
                    rects=[
                        (
                            _round(min(w.bbox[0] for w in ws)),
                            _round(min(w.bbox[1] for w in ws)),
                            _round(max(w.bbox[2] for w in ws)),
                            _round(max(w.bbox[3] for w in ws)),
                        )
                        for _, ws in ordered
                    ],
                )
            )
        return spans
