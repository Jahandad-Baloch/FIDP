# FILE: packages/core/src/fidp_core/geometry/geometry_index.py
"""
geometry_index.py - build a persistent geometry index for native (digital) bank-statement PDFs.

The index is the foundation for the JSON <-> PDF linking layer. It does NOT try to
understand the schema. It provides, per document:

  words      every word with a stable id, bbox, reading order, region and column role
  lines      words grouped by y-band
  segments   sub-spans of a line separated by wide gaps (separates side-by-side blocks that
             extract_text(layout=False) glues together, e.g. an address next to
             "Your account number:")
  rows       transaction rows rebuilt from geometry: date / description (multi-line) /
             withdrawn / deposited / balance cells, each with word ids and per-line rects
  label_values  "label ... $amount" pairs outside the table (summary block, totals)
  checks     arithmetic cross-checks (running-balance chain, summary totals)
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from statistics import median
from typing import Any

import pdfplumber


@dataclass
class Params:
    x_tolerance: float = 1
    y_tolerance: float = 3
    line_center_tol: float = 0.45
    seg_gap_factor: float = 1.6
    date_x_tol: float = 3.0
    col_cluster_gap: float = 15.0
    col_assign_tol: float = 12.0
    month_re: str = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
    table_header_keywords: list[str] = field(
        default_factory=lambda: ["date", "transactions", "withdrawn", "balance"]
    )
    header_prefix_keywords: list[str] = field(default_factory=lambda: ["amounts"])
    table_end_patterns: list[str] = field(default_factory=lambda: [r"closing balance"])

    @classmethod
    def from_geometry_rules(cls, rules: Any = None) -> Params:
        """Create Params from a fidp_contracts.alignment.GeometryRules instance or mapping."""
        if rules is None:
            return cls()
        kw: dict[str, Any] = {}
        if getattr(rules, "seg_gap_factor", None) is not None:
            kw["seg_gap_factor"] = rules.seg_gap_factor
        if getattr(rules, "col_cluster_gap", None) is not None:
            kw["col_cluster_gap"] = rules.col_cluster_gap
        if getattr(rules, "table_header_keywords", None):
            kw["table_header_keywords"] = list(rules.table_header_keywords)
        if getattr(rules, "row_start_pattern", None):
            kw["month_re"] = rules.row_start_pattern
        if getattr(rules, "table_end_patterns", None):
            kw["table_end_patterns"] = list(rules.table_end_patterns)
        return cls(**kw)


MONEY_RE = re.compile(r"^[\$\(\-]*\d[\d,]*\.\d{2}[\)\-]*$")
FOOTER_RE = re.compile(r"^(continued on next page|page \d+ of \d+)$", re.I)


def norm(text: str) -> str:
    """NFKC (expands ligatures, full-width forms), lowercase, collapse whitespace."""
    t = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"\s+", " ", t).strip()


def parse_money(text: str) -> Decimal | None:
    if not MONEY_RE.match(text):
        return None
    neg = "(" in text or text.endswith("-") or text.lstrip("$").startswith("-")
    digits = re.sub(r"[^\d.]", "", text)
    try:
        v = Decimal(digits)
    except InvalidOperation:
        return None
    return -v if neg else v


def _r(v: float) -> float:
    return round(float(v), 2)


def _union(boxes: Sequence[Sequence[float]]) -> list[float]:
    return [
        _r(min(b[0] for b in boxes)),
        _r(min(b[1] for b in boxes)),
        _r(max(b[2] for b in boxes)),
        _r(max(b[3] for b in boxes)),
    ]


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
    region: str = "other"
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
    rects: list[list[float]]


@dataclass
class Row:
    id: str
    page: int
    kind: str
    line_ids: list[str]
    bbox: list[float]
    band: list[float]
    cells: dict[str, Cell] = field(default_factory=dict)
    values: dict[str, str] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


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
        self._w: dict[str, Word] = {}
        self._l: dict[str, Line] = {}
        self._tmp: dict[str, Word] = {}
        self._carry: Decimal | None = None

    @classmethod
    def build(cls, pdf_path: str, params: Params | None = None) -> GeometryIndex:
        ix = cls(params)
        pending: list[tuple[int, list[dict[str, Any]]]] = []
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
                pending.append((pno, ix._find_rows(lines, pno)))
        ix.columns = ix._cluster_columns(pending)
        for pno, raw_rows in pending:
            ix._build_rows(pno, raw_rows)
        ix._build_label_values()
        ix._validate()
        ix._w = {w.id: w for w in ix.words}
        ix._l = {ln.id: ln for ln in ix.lines}
        return ix

    def _extract_lines(self, page: Any, pno: int) -> list[Line]:
        raw = page.extract_words(
            x_tolerance=self.p.x_tolerance,
            y_tolerance=self.p.y_tolerance,
            keep_blank_chars=False,
            use_text_flow=False,
            extra_attrs=["size"],
        )
        raw.sort(key=lambda w: ((w["top"] + w["bottom"]) / 2, w["x0"]))
        groups: list[list[dict[str, Any]]] = []
        for w in raw:
            c = (w["top"] + w["bottom"]) / 2
            if groups:
                g = groups[-1]
                gc = sum((x["top"] + x["bottom"]) / 2 for x in g) / len(g)
                if abs(c - gc) <= max(2.0, self.p.line_center_tol * w["size"]):
                    g.append(w)
                    continue
            groups.append([w])

        lines: list[Line] = []
        wn = 0
        for li, g in enumerate(groups):
            g.sort(key=lambda w: w["x0"])
            lid = f"p{pno}L{li}"
            ids: list[str] = []
            objs: list[Word] = []
            for w in g:
                wid = f"p{pno}w{wn}"
                wn += 1
                wo = Word(
                    wid,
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
                objs.append(wo)
                ids.append(wid)
            size = median(o.size for o in objs)
            seg_ids: list[str] = []
            cur: list[Word] = [objs[0]]
            segs_objs: list[list[Word]] = []
            for a, b in pairwise(objs):
                if b.x0 - a.x1 > self.p.seg_gap_factor * size:
                    segs_objs.append(cur)
                    cur = []
                cur.append(b)
            segs_objs.append(cur)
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
                ids,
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

    def _is_row_start(self, ws: list[Word]) -> bool:
        return (
            len(ws) >= 2
            and re.fullmatch(self.p.month_re, ws[0].text) is not None
            and re.fullmatch(r"\d{1,2}", ws[1].text) is not None
        )

    def _find_rows(self, lines: list[Line], pno: int) -> list[dict[str, Any]]:
        wmap = {w.id: w for w in self.words if w.page == pno}
        header_i: int | None = None
        req_keywords = [norm(kw) for kw in self.p.table_header_keywords]

        for i, ln in enumerate(lines):
            t = norm(ln.text)
            if req_keywords and all(kw in t for kw in req_keywords):
                header_i = i
                break
        if header_i is None:
            return []

        prefix_keywords = [norm(kw) for kw in self.p.header_prefix_keywords]
        for j in (header_i - 1, header_i):
            if j >= 0:
                ln_norm = norm(lines[j].text)
                is_prefix = any(kw in ln_norm for kw in prefix_keywords)
                if j == header_i or is_prefix:
                    lines[j].region = "table_header"
                    for wid in lines[j].word_ids:
                        wmap[wid].region = "table_header"

        cand: list[Line] = []
        for ln in lines[header_i + 1 :]:
            if ln.region == "furniture":
                break
            cand.append(ln)

        starts = [ln for ln in cand if self._is_row_start([wmap[i] for i in ln.word_ids])]
        if not starts:
            return []
        date_x0 = Counter(round(ln.x0) for ln in starts).most_common()
        top_count = date_x0[0][1]
        date_x = min(x for x, c in date_x0 if c == top_count)

        rows: list[dict[str, Any]] = []
        cur: dict[str, Any] | None = None
        for ln in cand:
            ws = [wmap[i] for i in ln.word_ids]
            if self._is_row_start(ws) and abs(ln.x0 - date_x) <= self.p.date_x_tol:
                cur = {"first": ln, "cont": []}
                rows.append(cur)
                tail_text = norm(" ".join(w.text for w in ws[2:])) or ""
                if any(re.search(pat, tail_text) for pat in self.p.table_end_patterns):
                    break
            elif cur is not None and ln.x0 > date_x + self.p.date_x_tol:
                cur["cont"].append(ln)
        return rows

    def _cluster_columns(self, pending: list[tuple[int, list[dict[str, Any]]]]) -> dict[str, Any]:
        xs: list[float] = []
        for _pno, rows in pending:
            for r in rows:
                for wid in r["first"].word_ids:
                    w = self._word_tmp(wid)
                    if MONEY_RE.match(w.text):
                        xs.append(w.x1)
        if not xs:
            return {}
        xs.sort()
        clusters: list[list[float]] = []
        cur: list[float] = [xs[0]]
        for a, b in pairwise(xs):
            if b - a > self.p.col_cluster_gap:
                clusters.append(cur)
                cur = []
            cur.append(b)
        clusters.append(cur)
        clusters = sorted(
            sorted(clusters, key=len, reverse=True)[:3], key=lambda c: sum(c) / len(c)
        )
        centers = [round(sum(c) / len(c), 2) for c in clusters]
        return {
            "centers": centers,
            "counts": [len(c) for c in clusters],
            "roles": None,
        }

    def _word_tmp(self, wid: str) -> Word:
        if len(self._tmp) != len(self.words):
            self._tmp = {w.id: w for w in self.words}
        return self._tmp[wid]

    def _role_options(self, n: int) -> list[tuple[str, ...]]:
        if n == 3:
            return [("withdrawn", "deposited", "balance")]
        if n == 2:
            return [("withdrawn", "balance"), ("deposited", "balance")]
        if n == 1:
            return [("balance",)]
        return []

    def _build_rows(self, pno: int, raw_rows: list[dict[str, Any]]) -> None:
        centers: list[float] = self.columns.get("centers", [])
        best: tuple[int, tuple[str, ...], list[Row]] | None = None
        for roles in self._role_options(len(centers)):
            rows = self._materialize(pno, raw_rows, centers, roles)
            fails = sum(1 for r in rows if r.checks.get("balance_chain") is False)
            if best is None or fails < best[0]:
                best = (fails, roles, rows)
        rows = best[2] if best else self._materialize(pno, raw_rows, [], ())
        if best:
            self.columns["roles"] = list(best[1])
        for r in rows:
            self._apply_row_to_words(r)
        if rows and "balance" in rows[-1].values:
            self._carry = Decimal(rows[-1].values["balance"])
        for i, r in enumerate(rows):
            prev_b = rows[i - 1].bbox[3] if i else None
            next_t = rows[i + 1].bbox[1] if i + 1 < len(rows) else None
            top = (prev_b + r.bbox[1]) / 2 if prev_b is not None else r.bbox[1] - 2
            bot = (r.bbox[3] + next_t) / 2 if next_t is not None else r.bbox[3] + 2
            r.band = [0.0, _r(top), self.pages[pno - 1]["width"], _r(bot)]
        self.rows.extend(rows)

    def _materialize(
        self,
        pno: int,
        raw_rows: list[dict[str, Any]],
        centers: list[float],
        roles: Sequence[str],
    ) -> list[Row]:
        out: list[Row] = []
        for n, rr in enumerate(raw_rows):
            first: Line = rr["first"]
            fw = [self._word_tmp(i) for i in first.word_ids]
            groups: dict[str, list[Word]] = {
                "date": fw[:2],
                "desc": [],
                "withdrawn": [],
                "deposited": [],
                "balance": [],
            }
            warnings: list[str] = []
            for w in fw[2:]:
                col: str | None = None
                if centers and MONEY_RE.match(w.text):
                    k = min(range(len(centers)), key=lambda i: abs(centers[i] - w.x1))
                    if abs(centers[k] - w.x1) <= self.p.col_assign_tol:
                        col = roles[k]
                if col:
                    groups[col].append(w)
                else:
                    groups["desc"].append(w)
                    if MONEY_RE.match(w.text):
                        warnings.append(f"unplaced_money:{w.id}")
            for cl in rr["cont"]:
                groups["desc"].extend(self._word_tmp(i) for i in cl.word_ids)

            desc_text = norm(" ".join(w.text for w in groups["desc"]))
            kind = (
                "opening_balance"
                if desc_text.startswith("opening balance")
                else "closing_balance"
                if desc_text.startswith("closing balance")
                else "txn"
            )
            cells: dict[str, Cell] = {}
            for col_name, ws in groups.items():
                if not ws:
                    continue
                by_line: dict[str, list[Word]] = {}
                for w in ws:
                    by_line.setdefault(w.line, []).append(w)
                cells[col_name] = Cell(
                    " ".join(w.text for w in ws),
                    [w.id for w in ws],
                    [_union([w.box for w in lw]) for lw in by_line.values()],
                )
            values: dict[str, str] = {}
            for role_name in ("withdrawn", "deposited", "balance"):
                if role_name in cells:
                    values[role_name] = str(parse_money(cells[role_name].text))
            allw = [w for ws in groups.values() for w in ws]
            out.append(
                Row(
                    f"p{pno}r{n}",
                    pno,
                    kind,
                    [first.id] + [c.id for c in rr["cont"]],
                    _union([w.box for w in allw]),
                    [],
                    cells,
                    values,
                    {},
                    warnings,
                )
            )
        self._chain_check(out, carry=self._carry)
        return out

    def _apply_row_to_words(self, r: Row) -> None:
        for role, cell in r.cells.items():
            for wid in cell.word_ids:
                w = self._word_tmp(wid)
                w.role, w.ref, w.region = role, r.id, "table"

    def _chain_check(self, rows: list[Row], carry: Decimal | None) -> None:
        prev = carry
        for r in rows:
            bal = Decimal(r.values["balance"]) if "balance" in r.values else None
            if r.kind == "opening_balance" and bal is not None:
                prev = bal
                continue
            if r.kind == "txn" and prev is not None and bal is not None:
                w = Decimal(r.values.get("withdrawn", "0"))
                d = Decimal(r.values.get("deposited", "0"))
                r.checks["balance_chain"] = prev - w + d == bal
            if bal is not None:
                prev = bal

    def _build_label_values(self) -> None:
        wmap = {w.id: w for w in self.words}
        smap = {s.id: s for s in self.segments}
        for ln in self.lines:
            if ln.region in ("table_header", "furniture"):
                continue
            ws = [wmap[i] for i in ln.word_ids]
            if any(w.region == "table" for w in ws):
                continue
            segs = [smap[s] for s in ln.seg_ids]
            for si, s in enumerate(segs):
                last = wmap[s.word_ids[-1]]
                if not MONEY_RE.match(last.text):
                    continue
                label_ws = [wmap[i] for i in s.word_ids[:-1]]
                if not label_ws and si > 0:
                    label_ws = [wmap[i] for i in segs[si - 1].word_ids]
                if not label_ws:
                    continue
                for w in label_ws:
                    w.region, w.role = "label", "label"
                last.region, last.role = "value", "value"

                kv_id = f"p{ln.page}kv{len(self.label_values)}"
                for w in [*label_ws, last]:
                    w.ref = kv_id

                self.label_values.append(
                    {
                        "id": kv_id,
                        "page": ln.page,
                        "label": " ".join(w.text for w in label_ws),
                        "label_norm": norm(" ".join(w.text for w in label_ws)),
                        "value": str(parse_money(last.text)),
                        "label_word_ids": [w.id for w in label_ws],
                        "value_word_ids": [last.id],
                        "rects": [_union([w.box for w in label_ws]), last.box],
                    }
                )

    def _validate(self) -> None:
        txns = [r for r in self.rows if r.kind == "txn"]
        w_sum = sum(
            (Decimal(r.values["withdrawn"]) for r in txns if "withdrawn" in r.values), Decimal(0)
        )
        d_sum = sum(
            (Decimal(r.values["deposited"]) for r in txns if "deposited" in r.values), Decimal(0)
        )
        chain = [r.checks.get("balance_chain") for r in txns]
        self.checks = {
            "rows": len(self.rows),
            "txns": len(txns),
            "balance_chain_failures": [
                r.id for r in txns if r.checks.get("balance_chain") is False
            ],
            "sum_withdrawn": str(w_sum),
            "sum_deposited": str(d_sum),
            "chain_coverage": f"{sum(1 for c in chain if c is not None)}/{len(chain)}",
        }
        for lv in self.label_values:
            if "total withdrawals" in lv["label_norm"]:
                self.checks["summary_withdrawals_match"] = Decimal(lv["value"]) == w_sum
            if "total deposits" in lv["label_norm"]:
                self.checks["summary_deposits_match"] = Decimal(lv["value"]) == d_sum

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
        rx0, ry0, rx1, ry1 = rect[0], rect[1], rect[2], rect[3]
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
        spans: list[dict[str, Any]] = []
        for pg, lines in sorted(by_page.items()):
            ws = [w for lw in lines.values() for w in lw]
            spans.append(
                {
                    "page": pg,
                    "word_ids": [w.id for w in ws],
                    "rects": [_union([w.box for w in lw]) for lw in lines.values()],
                }
            )
        return spans

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "params": asdict(self.p),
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
