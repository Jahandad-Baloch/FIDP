# packages/core/src/fidp_core/geometry/geometry_index.py
"""Persistent geometry index for native (digital) financial PDFs  (v2, header-driven).

Pipeline
    1. words     pdfplumber chars -> words (de-duplicated, upright only, so rotated
                 margin barcodes / watermarks never pollute rows)
    2. lines     vertical-overlap clustering (robust to mixed font sizes)
    3. segments  adaptive horizontal gaps (em-relative)
    4. table     header detection by *semantic lexicon* on word n-grams
                 -> columns with roles come from the header, NOT from clustering the data
    5. rows      row-start = date-in-date-column OR numeric token inside a numeric column;
                 continuation = indented, text-only, vertically adjacent line
    6. cells     one Cell per column per row, *always* present; empty cells carry the
                 column x-interval x row y-band as bbox so a UI can still highlight them
    7. checks    balance chain (+ swap diagnosis), totals reconciliation
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from statistics import median
from typing import Any

import pdfplumber

# --------------------------------------------------------------------------- lexicon
# role -> header phrases. "desc" is kept as the canonical text-column role name for
# backwards compatibility with downstream consumers.
DEFAULT_LEXICON: dict[str, list[str]] = {
    "date": ["date", "posted", "post date", "trans date", "transaction date", "txn date"],
    "desc": [
        "description",
        "transactions",
        "transaction",
        "details",
        "item",
        "items",
        "particulars",
        "narrative",
        "memo",
        "item details",
        "description of goods",
    ],
    "withdrawn": [
        "withdrawn",
        "withdrawal",
        "withdrawals",
        "debit",
        "debits",
        "paid out",
        "money out",
        "charge",
        "charges",
        "payments",
    ],
    "deposited": ["deposited", "deposit", "deposits", "credit", "credits", "paid in", "money in"],
    "balance": ["balance", "running balance"],
    "qty": ["qty", "quantity", "units", "hours", "hrs"],
    "unit_price": ["unit price", "price", "rate", "unit cost", "unit"],
    "amount": ["amount", "amounts", "total", "line total", "extended"],
}
NUMERIC_ROLES = {"withdrawn", "deposited", "balance", "amount", "qty", "unit_price"}
SPECIFIC_NUMERIC = {"withdrawn", "deposited", "balance", "qty", "unit_price"}


@dataclass
class Params:
    x_tolerance: float = 1.0
    y_tolerance: float = 3.0
    line_overlap: float = 0.5  # min vertical overlap ratio to join a line
    seg_gap_em: float = 1.0  # horizontal gap (x font size) that splits segments
    align_tol_em: float = 2.5  # numeric token <-> column header tolerance (x char width)
    cont_gap_lines: float = 1.8  # max gap (x line height) for a continuation line
    table_gap_lines: float = 6.0  # gap that ends a table
    min_header_roles: int = 2
    min_header_coverage: float = 0.6
    lexicon: dict[str, list[str]] = field(
        default_factory=lambda: {k: list(v) for k, v in DEFAULT_LEXICON.items()}
    )
    # line-item tables end at these (matched on the start of a line)
    table_end_patterns: list[str] = field(
        default_factory=lambda: [
            r"^(?:sub\s*total|total|tax|gst|hst|pst|vat|amount due|balance due|"
            r"payment (?:details|terms)|thank you)\b"
        ]
    )
    # statement tables: row whose description matches is the last row
    statement_end_pattern: str = r"^(?:closing|ending) balance"
    opening_pattern: str = r"^(?:opening|beginning|previous) balance|^balance forward"

    @classmethod
    def from_geometry_rules(cls, rules: Any = None) -> Params:
        """Honour the subset of fidp_contracts GeometryRules that still applies."""
        if rules is None:
            return cls()
        kw: dict[str, Any] = {}
        if getattr(rules, "seg_gap_factor", None) is not None:
            kw["seg_gap_em"] = rules.seg_gap_factor
        if getattr(rules, "table_end_patterns", None):
            kw["table_end_patterns"] = list(rules.table_end_patterns)
        return cls(**kw)

    def keyword_map(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for role, phrases in self.lexicon.items():
            for ph in phrases:
                out[" ".join(_tok(t) for t in ph.split())] = role
        return out


# --------------------------------------------------------------------------- helpers
MONEY_RE = re.compile(r"^[\$\€\£\¥\(\-]*\d[\d,]*\.\d{2}[\)\-]*$")
NUM_RE = re.compile(r"^\d+(?:\.\d{1,4})?$")
FOOTER_RE = re.compile(r"^(continued on next page|page \d+ of \d+|page \d+|\d+ of \d+)$", re.I)
_MON = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_NUMDATE = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?|\d{1,2}\.\d{1,2}\.\d{2,4})$"
)


def norm(text: str) -> str:
    """NFKC (ligatures, full-width), lowercase, collapse whitespace."""
    t = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"\s+", " ", t).strip()


def _tok(text: str) -> str:
    return re.sub(r"[^\w]", "", norm(text))


def parse_money(text: str) -> Decimal | None:
    t = text.strip()
    if not MONEY_RE.match(t):
        return None
    neg = "(" in t or t.endswith("-") or t.lstrip("$€£¥(").startswith("-")
    try:
        v = Decimal(re.sub(r"[^\d.]", "", t))
    except InvalidOperation:
        return None
    return -v if neg else v


def _dec(s: str | None) -> Decimal | None:
    if s is None:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _r(v: float) -> float:
    return round(float(v), 2)


def _union(boxes: Sequence[Sequence[float]]) -> list[float]:
    return [
        _r(min(b[0] for b in boxes)),
        _r(min(b[1] for b in boxes)),
        _r(max(b[2] for b in boxes)),
        _r(max(b[3] for b in boxes)),
    ]


def date_prefix_len(ws: Sequence[Word]) -> int:
    """Number of leading words forming a date ('Aug 17', '17 Aug 2026', '2026-08-17', ...)."""
    if not ws:
        return 0
    t = [w.text for w in ws[:3]]
    if _NUMDATE.match(t[0]):
        return 1
    if re.fullmatch(_MON, t[0], re.I) and len(t) > 1 and re.fullmatch(r"\d{1,2},?", t[1]):
        return 3 if len(t) > 2 and re.fullmatch(r"\d{4}", t[2]) else 2
    if re.fullmatch(r"\d{1,2}", t[0]) and len(t) > 1 and re.fullmatch(_MON, t[1], re.I):
        return 3 if len(t) > 2 and re.fullmatch(r"\d{4}", t[2]) else 2
    return 0


# --------------------------------------------------------------------------- data model
@dataclass
class Word:
    id: str
    page: int
    text: str
    norm: str
    x0: float
    top: float
    x1: float
    bottom: float
    size: float
    line: str = ""
    seg: str = ""
    region: str = "other"  # other|furniture|margin|table_header|table|label|value
    role: str | None = None
    ref: str | None = None

    @property
    def box(self) -> list[float]:
        return [self.x0, self.top, self.x1, self.bottom]


@dataclass
class Line:
    id: str
    page: int
    idx: int
    x0: float
    top: float
    x1: float
    bottom: float
    text: str
    word_ids: list[str]
    seg_ids: list[str]
    region: str = "other"

    @property
    def bbox(self) -> list[float]:
        return [self.x0, self.top, self.x1, self.bottom]

    box = bbox


@dataclass
class Segment:
    id: str
    line: str
    text: str
    word_ids: list[str]
    bbox: list[float]


@dataclass
class Cell:
    text: str
    word_ids: list[str]
    rects: list[list[float]]  # one tight rect per text line (for multi-line highlighting)
    bbox: list[float] = field(default_factory=list)  # union, or the empty slot if empty
    empty: bool = False


@dataclass
class Row:
    id: str
    page: int
    kind: str
    line_ids: list[str]
    bbox: list[float]
    band: list[float]
    cells: dict[str, Cell] = field(default_factory=dict)
    values: dict[str, str | None] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class Column:
    role: str
    x0: float
    x1: float
    numeric: bool
    anchor: float  # numeric: refined right edge. text: left edge.
    header_word_ids: list[str] = field(default_factory=list)
    implicit: bool = False


# --------------------------------------------------------------------------- index
class GeometryIndex:
    def __init__(self, params: Params | None = None):
        self.p = params or Params()
        self.pages: list[dict[str, Any]] = []
        self.words: list[Word] = []
        self.lines: list[Line] = []
        self.segments: list[Segment] = []
        self.rows: list[Row] = []
        self.label_values: list[dict[str, Any]] = []
        self.checks: dict[str, Any] = {}
        self.columns: dict[str, Any] = {}
        self.table_kind: str = "transactions"
        self._w: dict[str, Word] = {}
        self._l: dict[str, Line] = {}
        self._kw = self.p.keyword_map()
        self._cols: list[Column] | None = None  # table carried across pages
        self._kinds: list[str] = []
        self._carry: Decimal | None = None

    # ---------------------------------------------------------------- build
    @classmethod
    def build(cls, pdf_path: str, params: Params | None = None) -> GeometryIndex:
        ix = cls(params)
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                pno = page.page_number
                ix.pages.append(
                    {
                        "page": pno,
                        "width": _r(page.width),
                        "height": _r(page.height),
                        "rotation": page.rotation,
                        "mediabox": [_r(v) for v in page.mediabox],
                        "cropbox": [_r(v) for v in page.cropbox],
                    }
                )
                lines = ix._extract_lines(page, pno)
                ix._parse_table_page(lines, pno)  # sequential: header/balance carry over pages
        ix.table_kind = "line_items" if "line_items" in ix._kinds else "transactions"
        ix._build_label_values()
        ix._validate()
        ix._l = {ln.id: ln for ln in ix.lines}
        return ix

    # ---------------------------------------------------------------- words / lines / segments
    def _extract_lines(self, page: Any, pno: int) -> list[Line]:
        try:
            src = page.dedupe_chars()
            raw = src.extract_words(
                x_tolerance=self.p.x_tolerance,
                y_tolerance=self.p.y_tolerance,
                keep_blank_chars=False,
                use_text_flow=False,
                extra_attrs=["size", "upright"],
            )
            # Fallback if dedupe_chars stripped all characters
            if not raw and getattr(page, "chars", None):
                src = page
                raw = src.extract_words(
                    x_tolerance=self.p.x_tolerance,
                    y_tolerance=self.p.y_tolerance,
                    keep_blank_chars=False,
                    use_text_flow=False,
                    extra_attrs=["size", "upright"],
                )
        except Exception:
            src = page
            raw = src.extract_words(
                x_tolerance=self.p.x_tolerance,
                y_tolerance=self.p.y_tolerance,
                keep_blank_chars=False,
                use_text_flow=False,
                extra_attrs=["size", "upright"],
            )

        words_clean = [w for w in raw if w.get("text", "").strip()]
        # Check if upright filter preserves text; if it strips 100% of words, do not discard text
        words_upright = [w for w in words_clean if bool(w.get("upright", True))]
        raw = words_upright or words_clean

        raw.sort(key=lambda w: (w["top"], w["x0"]))

        groups: list[dict[str, Any]] = []
        for w in raw:
            h = w["bottom"] - w["top"]
            tgt = None
            for g in reversed(groups[-4:]):
                ov = min(g["bottom"], w["bottom"]) - max(g["top"], w["top"])
                if h > 0 and ov >= self.p.line_overlap * min(h, g["bottom"] - g["top"]):
                    tgt = g
                    break
            if tgt is None:
                groups.append({"top": w["top"], "bottom": w["bottom"], "ws": [w]})
            else:
                tgt["ws"].append(w)
                tgt["top"] = min(tgt["top"], w["top"])
                tgt["bottom"] = max(tgt["bottom"], w["bottom"])
        groups.sort(key=lambda g: g["top"])

        lines: list[Line] = []
        wn = 0
        for li, g in enumerate(groups):
            g["ws"].sort(key=lambda w: w["x0"])
            lid = f"p{pno}L{li}"
            objs: list[Word] = []
            for w in g["ws"]:
                wo = Word(
                    f"p{pno}w{wn}",
                    pno,
                    w["text"],
                    norm(w["text"]),
                    _r(w["x0"]),
                    _r(w["top"]),
                    _r(w["x1"]),
                    _r(w["bottom"]),
                    _r(w["size"]),
                    line=lid,
                )
                wn += 1
                objs.append(wo)
                self._w[wo.id] = wo
            size = median(o.size for o in objs)
            segs_objs: list[list[Word]] = [[objs[0]]]
            for a, b in pairwise(objs):
                if b.x0 - a.x1 > self.p.seg_gap_em * size:
                    segs_objs.append([])
                segs_objs[-1].append(b)
            seg_ids: list[str] = []
            for si, so in enumerate(segs_objs):
                sid = f"{lid}s{si}"
                for o in so:
                    o.seg = sid
                self.segments.append(
                    Segment(
                        sid,
                        lid,
                        " ".join(o.text for o in so),
                        [o.id for o in so],
                        _union([o.box for o in so]),
                    )
                )
                seg_ids.append(sid)
            ln = Line(
                lid,
                pno,
                li,
                min(o.x0 for o in objs),
                min(o.top for o in objs),
                max(o.x1 for o in objs),
                max(o.bottom for o in objs),
                " ".join(o.text for o in objs),
                [o.id for o in objs],
                seg_ids,
            )
            if FOOTER_RE.match(norm(ln.text)):
                ln.region = "furniture"
                for o in objs:
                    o.region = "furniture"
            self.words.extend(objs)
            self.lines.append(ln)
            lines.append(ln)
        return lines

    def _lw(self, ln: Line) -> list[Word]:
        return [self._w[i] for i in ln.word_ids]

    # ---------------------------------------------------------------- header detection
    def _header_cells(self, ws: list[Word]) -> list[dict[str, Any]]:
        """Match word n-grams against the lexicon; returns header cells with geometry."""
        n = len(ws)
        cells: list[dict[str, Any]] = []
        i = 0
        while i < n:
            hit = False
            for k in (3, 2, 1):
                seq = ws[i : i + k]
                if len(seq) < k or any(not _tok(s.text) for s in seq):
                    continue
                if any(b.x0 - a.x1 > 1.5 * a.size for a, b in pairwise(seq)):
                    continue
                ph = " ".join(_tok(s.text) for s in seq)
                role = self._kw.get(ph) or (self._kw.get(ph[:-1]) if ph.endswith("s") else None)
                if role:
                    cells.append({"role": role, "words": list(seq), "end": i + k - 1})
                    i += k
                    hit = True
                    break
            if not hit:
                i += 1
        # absorb unit suffixes like "($)" / "(CAD)" that follow a header cell
        for c in cells:
            j = c["end"] + 1
            if (
                j < n
                and re.fullmatch(r"\([^)]*\)", ws[j].text)
                and (ws[j].x0 - c["words"][-1].x1 <= 1.5 * ws[j].size)
            ):
                c["words"].append(ws[j])
        for c in cells:
            c["x0"] = min(w.x0 for w in c["words"])
            c["x1"] = max(w.x1 for w in c["words"])
        # drop generic "Amount(s)/Total" modifiers glued to a more specific neighbour
        keep = []
        for idx, c in enumerate(cells):
            if c["role"] == "amount":
                right = cells[idx + 1] if idx + 1 < len(cells) else None
                left = cells[idx - 1] if idx else None
                if (
                    right
                    and right["role"] in SPECIFIC_NUMERIC
                    and right["x0"] - c["x1"] <= 1.5 * c["words"][0].size
                ) or (
                    left
                    and left["role"] in SPECIFIC_NUMERIC
                    and c["x0"] - left["x1"] <= 1.5 * c["words"][0].size
                ):
                    continue
            keep.append(c)
        return keep

    def _columns_from_header(self, cells: list[dict[str, Any]]) -> list[Column]:
        cols: list[Column] = []
        seen: set[str] = set()
        for c in sorted(cells, key=lambda c: c["x0"]):
            if c["role"] in seen:
                continue
            seen.add(c["role"])
            num = c["role"] in NUMERIC_ROLES
            cols.append(
                Column(
                    c["role"],
                    c["x0"],
                    c["x1"],
                    num,
                    c["x1"] if num else c["x0"],
                    [w.id for w in c["words"]],
                )
            )
        if "desc" not in seen:  # synthesize description column between date and first number
            date = next((c for c in cols if c.role == "date"), None)
            first_num = next((c for c in cols if c.numeric), None)
            left = date.x1 if date else (cols[0].x0 if cols else 0.0)
            right = first_num.x0 if first_num else left + 100
            if right > left:
                cols.append(Column("desc", left, right, False, left, implicit=True))
        cols.sort(key=lambda c: c.x0)
        return cols

    @staticmethod
    def _kind_of(cols: list[Column]) -> str:
        roles = {c.role for c in cols}
        if "balance" in roles and roles & {"withdrawn", "deposited", "amount", "date"}:
            return "transactions"
        return "line_items"

    # ---------------------------------------------------------------- per-page table parsing
    def _parse_table_page(self, lines: list[Line], pno: int) -> None:
        if not lines:
            return
        ws_all = [w for ln in lines for w in self._lw(ln)]
        cw = (
            median((w.x1 - w.x0) / len(w.text) for w in ws_all if len(w.text) >= 3)
            if any(len(w.text) >= 3 for w in ws_all)
            else 5.0
        )
        line_h = median(ln.bottom - ln.top for ln in lines)

        # candidate header lines, best first
        cands: list[tuple[tuple[int, float], int, list[dict[str, Any]]]] = []
        for i, ln in enumerate(lines):
            ws = self._lw(ln)
            if any(MONEY_RE.match(w.text) for w in ws):
                continue
            cells = self._header_cells(ws)
            roles = {c["role"] for c in cells}
            if len(roles) < self.p.min_header_roles or not roles & NUMERIC_ROLES:
                continue
            cov = sum(len(c["words"]) for c in cells) / len(ws)
            if cov >= self.p.min_header_coverage:
                cands.append(((len(roles), cov), i, cells))
        cands.sort(key=lambda t: (-t[0][0], -t[0][1], t[1]))

        chosen: tuple[int, list[Column], list[dict[str, Any]], set[str]] | None = None
        for _, hi, cells in cands:
            cols = self._columns_from_header(cells)
            raw, margin = self._segment_rows(lines, hi + 1, cols, cw, line_h)
            if raw:
                chosen = (hi, cols, raw, margin)
                break
        source = "header"
        if chosen is None and self._cols:  # continuation page without a repeated header
            cols = self._cols
            raw, margin = self._segment_rows(lines, 0, cols, cw, line_h)
            if any(r["strong"] for r in raw):
                chosen = (-1, cols, raw, margin)
                source = "carried"
        if chosen is None:
            return
        hi, cols, raw, margin = chosen
        self._cols = cols
        kind = self._kind_of(cols)
        self._kinds.append(kind)

        for wid in margin:
            self._w[wid].region = "margin"
        if hi >= 0:
            self._mark_header(lines, hi)
        self._refine_anchors(raw, cols, cw)
        rows = self._materialize(pno, raw, cols, kind, cw)
        if kind == "transactions":
            self._chain_check(rows)
        for r in rows:
            for role, cell in r.cells.items():
                for wid in cell.word_ids:
                    w = self._w[wid]
                    w.role, w.ref, w.region = role, r.id, "table"
        self._set_bands(rows, pno)
        self.rows.extend(rows)
        self.columns = {
            "source": source,
            "roles": [c.role for c in cols],
            "centers": [_r(c.anchor) for c in cols if c.numeric],
            "columns": [asdict(c) for c in cols],
        }

    def _mark_header(self, lines: list[Line], hi: int) -> None:
        group = [hi]
        hdr = [self._w[w] for w in lines[hi].word_ids]
        x0, x1 = min(w.x0 for w in hdr), max(w.x1 for w in hdr)
        j = hi - 1  # stacked header modifiers ("Amounts" above "withdrawn ($)")
        while j >= 0 and hi - j <= 2:
            ws = self._lw(lines[j])
            # Never absorb value-bearing metadata (dates/numbers) or prose lines.
            if any(MONEY_RE.match(w.text) or any(ch.isdigit() for ch in w.text) for w in ws):
                break
            if not self._header_cells(ws):
                break
            if not all(w.x1 >= x0 - 2 and w.x0 <= x1 + 2 for w in ws):
                break
            group.append(j)
            j -= 1
        for g in group:
            lines[g].region = "table_header"
            for w in self._lw(lines[g]):
                w.region = "table_header"

    # ---------------------------------------------------------------- row segmentation
    def _numeric_col(self, w: Word, cols: list[Column], cw: float) -> Column | None:
        tol = self.p.align_tol_em * cw
        xc = (w.x0 + w.x1) / 2
        best: tuple[float, Column] | None = None
        for c in cols:
            if not c.numeric:
                continue
            ok = MONEY_RE.match(w.text) or (c.role == "qty" and NUM_RE.match(w.text))
            if not ok or w.x1 < c.x0 - tol or w.x0 > c.x1 + tol:
                continue
            d = min(abs(w.x1 - c.anchor), abs(xc - (c.x0 + c.x1) / 2))
            if best is None or d < best[0]:
                best = (d, c)
        return best[1] if best else None

    def _segment_rows(
        self, lines: list[Line], start: int, cols: list[Column], cw: float, line_h: float
    ) -> tuple[list[dict[str, Any]], set[str]]:
        kind = self._kind_of(cols)
        date_col = next((c for c in cols if c.role == "date"), None)
        desc_col = next((c for c in cols if c.role == "desc"), None)
        left_guard = (
            (date_col.x0 + 3 * cw) if date_col else (desc_col.x0 - 2 * cw if desc_col else 0)
        )
        t_left = min(c.x0 for c in cols) - 2 * cw
        t_right = max(c.x1 for c in cols) + 6 * cw

        rows: list[dict[str, Any]] = []
        margin: set[str] = set()
        cur: dict[str, Any] | None = None
        prev_bottom: float | None = None
        for ln in lines[max(start, 0) :]:
            if ln.region == "furniture":
                break
            allw = self._lw(ln)
            ws = []
            for w in allw:
                if w.x0 < t_left or w.x0 > t_right:  # barcode digits, edge noise
                    margin.add(w.id)
                else:
                    ws.append(w)
            if not ws:
                continue
            text = norm(" ".join(w.text for w in ws))
            if kind == "line_items" and any(re.search(p, text) for p in self.p.table_end_patterns):
                break
            if prev_bottom is not None and ln.top - prev_bottom > self.p.table_gap_lines * line_h:
                break

            dn = date_prefix_len(ws) if date_col and abs(ws[0].x0 - date_col.x0) <= 4 * cw else 0
            nums = [w for w in ws[dn:] if self._numeric_col(w, cols, cw)]
            is_start = bool(nums) or (kind == "transactions" and dn > 0)
            if is_start:
                cur = {
                    "first": ln,
                    "cont": [],
                    "fw": ws,
                    "cw_": [],
                    "dn": dn,
                    "strong": bool(nums) and (dn > 0 or kind == "line_items"),
                }
                rows.append(cur)
                tail = norm(" ".join(w.text for w in ws[dn:]))
                prev_bottom = ln.bottom
                if kind == "transactions" and re.search(self.p.statement_end_pattern, tail):
                    break
            elif (
                cur is not None
                and ws[0].x0 > left_guard
                and ln.top - (prev_bottom or ln.top) <= self.p.cont_gap_lines * line_h
            ):
                cur["cont"].append(ln)
                cur["cw_"].extend(ws)
                prev_bottom = ln.bottom
            else:
                cur = None
                prev_bottom = ln.bottom
        return rows, margin

    def _refine_anchors(self, raw: list[dict[str, Any]], cols: list[Column], cw: float) -> None:
        samples: dict[str, list[float]] = defaultdict(list)
        for rr in raw:
            for w in rr["fw"][rr["dn"] :]:
                c = self._numeric_col(w, cols, cw)
                if c:
                    samples[c.role].append(w.x1)
        for c in cols:
            if c.numeric and samples[c.role]:
                c.anchor = median(samples[c.role])

    # ---------------------------------------------------------------- cells / rows
    def _materialize(
        self, pno: int, raw: list[dict[str, Any]], cols: list[Column], kind: str, cw: float
    ) -> list[Row]:
        out: list[Row] = []
        for n, rr in enumerate(raw):
            first: Line = rr["first"]
            groups: dict[str, list[Word]] = {c.role: [] for c in cols}
            groups.setdefault("desc", [])
            warnings: list[str] = []
            dn = rr["dn"]
            for w in rr["fw"][:dn]:
                groups["date" if "date" in groups else "desc"].append(w)
            for w in rr["fw"][dn:]:
                c = self._numeric_col(w, cols, cw)
                groups[c.role if c else "desc"].append(w)
            groups["desc"].extend(rr["cw_"])
            groups["desc"].sort(key=lambda w: (w.top, w.x0))

            cells: dict[str, Cell] = {}
            row_top, row_bot = first.top, first.bottom
            for c in (
                cols
                if any(c.role == "desc" for c in cols)
                else [*cols, Column("desc", 0, 0, False, 0)]
            ):
                ws = groups.get(c.role, [])
                if ws:
                    by_line: dict[str, list[Word]] = {}
                    for w in ws:
                        by_line.setdefault(w.line, []).append(w)
                    rects = [_union([w.box for w in lw]) for lw in by_line.values()]
                    cells[c.role] = Cell(
                        " ".join(w.text for w in ws), [w.id for w in ws], rects, _union(rects)
                    )
                else:  # keep an addressable (empty) cell so UIs can still link it
                    cells[c.role] = Cell(
                        "", [], [], [_r(c.x0), _r(row_top), _r(c.x1), _r(row_bot)], True
                    )

            values: dict[str, str | None] = {}
            for c in cols:
                if not c.numeric:
                    continue
                cell = cells[c.role]
                if cell.empty:
                    values[c.role] = None
                    continue
                if len(cell.word_ids) > 1:
                    warnings.append(f"multiple_tokens_in_cell:{c.role}")
                v = parse_money(cell.text)
                if v is not None:
                    values[c.role] = str(v)
                elif c.role == "qty" and NUM_RE.match(cell.text.strip()):
                    values[c.role] = cell.text.strip()
                else:
                    values[c.role] = None
                    warnings.append(f"unparseable_numeric:{c.role}:{cell.text}")

            allw = [w for ws in groups.values() for w in ws]
            if kind == "transactions":
                d = norm(cells["desc"].text)
                rk = (
                    "opening_balance"
                    if re.search(self.p.opening_pattern, d)
                    else "closing_balance"
                    if re.search(self.p.statement_end_pattern, d)
                    else "txn"
                )
            else:
                rk = "line_item"
            out.append(
                Row(
                    f"p{pno}r{n}",
                    pno,
                    rk,
                    [first.id] + [x.id for x in rr["cont"]],
                    _union([w.box for w in allw]) if allw else first.bbox,
                    [],
                    cells,
                    values,
                    {},
                    warnings,
                )
            )
        return out

    @staticmethod
    def _set_bands_for(rows: list[Row], width: float) -> None:
        for i, r in enumerate(rows):
            prev_b = rows[i - 1].bbox[3] if i else None
            next_t = rows[i + 1].bbox[1] if i + 1 < len(rows) else None
            top = (prev_b + r.bbox[1]) / 2 if prev_b is not None else r.bbox[1] - 2
            bot = (r.bbox[3] + next_t) / 2 if next_t is not None else r.bbox[3] + 2
            r.band = [0.0, _r(top), width, _r(bot)]

    def _set_bands(self, rows: list[Row], pno: int) -> None:
        self._set_bands_for(rows, self.pages[pno - 1]["width"])

    def _chain_check(self, rows: list[Row]) -> None:
        prev = self._carry
        for r in rows:
            bal = _dec(r.values.get("balance"))
            if r.kind == "opening_balance" and bal is not None:
                prev = bal
                continue
            if prev is not None and bal is not None:
                if r.kind == "txn":
                    w = _dec(r.values.get("withdrawn")) or Decimal(0)
                    d = _dec(r.values.get("deposited")) or Decimal(0)
                    a = _dec(r.values.get("amount")) or Decimal(0)  # signed single column
                    delta = d - w + a
                    ok = prev + delta == bal
                    r.checks["balance_chain"] = ok
                    if not ok and prev - delta == bal:
                        r.warnings.append("possible_withdrawn_deposited_column_swap")
                elif r.kind == "closing_balance":
                    r.checks["closing_matches_chain"] = prev == bal
            if bal is not None:
                prev = bal
        self._carry = prev

    # ---------------------------------------------------------------- key/value summary blocks
    def _build_label_values(self) -> None:
        smap = {s.id: s for s in self.segments}
        for ln in self.lines:
            if ln.region in ("table_header", "furniture"):
                continue
            ws = [w for w in self._lw(ln) if w.region != "margin"]
            if not ws or any(w.region == "table" for w in ws):
                continue
            segs = [smap[s] for s in ln.seg_ids]
            for si, s in enumerate(segs):
                sw = [self._w[i] for i in s.word_ids if self._w[i].region != "margin"]
                if not sw or not MONEY_RE.match(sw[-1].text):
                    continue
                last = sw[-1]
                label_ws = sw[:-1]
                if not label_ws and si > 0:
                    label_ws = [self._w[i] for i in segs[si - 1].word_ids]
                if not label_ws:
                    continue
                for w in label_ws:
                    w.region, w.role = "label", "label"
                last.region, last.role = "value", "value"
                kv = f"p{ln.page}kv{len(self.label_values)}"
                for w in [*label_ws, last]:
                    w.ref = kv
                label = " ".join(w.text for w in label_ws)
                self.label_values.append(
                    {
                        "id": kv,
                        "page": ln.page,
                        "label": label,
                        "label_norm": norm(label),
                        "value": str(parse_money(last.text)),
                        "label_word_ids": [w.id for w in label_ws],
                        "value_word_ids": [last.id],
                        "rects": [_union([w.box for w in label_ws]), last.box],
                    }
                )

    # ---------------------------------------------------------------- validation
    def _validate(self) -> None:
        def total(rows: list[Row], key: str) -> Decimal:
            vals: list[Decimal] = []
            for r in rows:
                val_str = r.values.get(key)
                if val_str is not None:
                    d = _dec(val_str)
                    if d is not None:
                        vals.append(d)
            return sum(vals, Decimal(0))

        if self.table_kind == "line_items":
            items = [r for r in self.rows if r.kind == "line_item"]
            self.checks = {
                "rows": len(self.rows),
                "line_items": len(items),
                "sum_amount": str(total(items, "amount")),
            }
            for lv in self.label_values:
                if "total" in lv["label_norm"]:
                    self.checks["summary_total_found"] = True
            return
        txns = [r for r in self.rows if r.kind == "txn"]
        chain = [r.checks.get("balance_chain") for r in txns]
        w_sum, d_sum = total(txns, "withdrawn"), total(txns, "deposited")
        self.checks = {
            "rows": len(self.rows),
            "txns": len(txns),
            "balance_chain_failures": [
                r.id for r in txns if r.checks.get("balance_chain") is False
            ],
            "sum_withdrawn": str(w_sum),
            "sum_deposited": str(d_sum),
            "chain_coverage": f"{sum(c is not None for c in chain)}/{len(chain)}",
        }
        for lv in self.label_values:
            if "total withdrawals" in lv["label_norm"]:
                self.checks["summary_withdrawals_match"] = Decimal(lv["value"]) == w_sum
            if "total deposits" in lv["label_norm"]:
                self.checks["summary_deposits_match"] = Decimal(lv["value"]) == d_sum

    # ---------------------------------------------------------------- queries
    def word(self, wid: str) -> Word:
        return self._w[wid]

    def hit_test(self, page: int, x: float, y: float, pad: float = 1.5) -> Word | None:
        best: Word | None = None
        bd = pad + 1e-9
        for w in self.words:
            if w.page != page:
                continue
            dx = max(w.x0 - x, 0.0, x - w.x1)
            dy = max(w.top - y, 0.0, y - w.bottom)
            d = (dx * dx + dy * dy) ** 0.5
            if d < bd:
                best, bd = w, d
        return best

    def row_at(self, page: int, y: float) -> Row | None:
        for r in self.rows:
            if r.page == page and r.band[1] <= y <= r.band[3]:
                return r
        return None

    def words_in_rect(
        self, page: int, rect: Sequence[float], min_overlap: float = 0.5
    ) -> list[Word]:
        rx0, ry0, rx1, ry1 = rect[:4]
        hits: list[Word] = []
        for w in self.words:
            if w.page != page:
                continue
            ox = max(0.0, min(w.x1, rx1) - max(w.x0, rx0))
            oy = max(0.0, min(w.bottom, ry1) - max(w.top, ry0))
            area = max((w.x1 - w.x0) * (w.bottom - w.top), 1e-6)
            if ox * oy / area >= min_overlap:
                hits.append(w)
        return sorted(hits, key=lambda w: w.id)

    def spans_for(self, word_ids: list[str]) -> list[dict[str, Any]]:
        by_page: dict[int, dict[str, list[Word]]] = {}
        for i in word_ids:
            w = self._w[i]
            by_page.setdefault(w.page, {}).setdefault(w.line, []).append(w)
        return [
            {
                "page": pg,
                "word_ids": [w.id for lw in lines.values() for w in lw],
                "rects": [_union([w.box for w in lw]) for lw in lines.values()],
            }
            for pg, lines in sorted(by_page.items())
        ]

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 2,
            "params": asdict(self.p),
            "table_kind": self.table_kind,
            "pages": self.pages,
            "columns": self.columns,
            "checks": self.checks,
            "words": [asdict(w) for w in self.words],
            "lines": [asdict(ln) for ln in self.lines],
            "segments": [asdict(s) for s in self.segments],
            "rows": [asdict(r) for r in self.rows],
            "label_values": self.label_values,
        }

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=1)
