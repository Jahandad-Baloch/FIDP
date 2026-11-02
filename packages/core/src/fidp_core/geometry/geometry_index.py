# packages/core/src/fidp_core/geometry/geometry_index.py
"""Persistent geometry index for native (digital) financial PDFs.

Extracts words, lines, segments, tables (bank statements or invoice line-items),
and non-table key-value summary blocks.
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
    col_assign_tol: float = 14.0
    month_re: str = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
    # Bank statement table headers
    statement_header_keywords: list[str] = field(
        default_factory=lambda: ["date", "transactions", "withdrawn", "balance"]
    )
    # Invoice line item table headers
    invoice_header_keywords: list[str] = field(
        default_factory=lambda: [
            "description",
            "qty",
            "quantity",
            "unit price",
            "price",
            "rate",
            "amount",
            "total",
            "item",
            "details",
        ]
    )
    header_prefix_keywords: list[str] = field(
        default_factory=lambda: ["amounts", "item details", "description of goods"]
    )
    table_end_patterns: list[str] = field(
        default_factory=lambda: [
            r"closing balance",
            r"sub\s*total",
            r"total\s*(?:due|amount|cad|usd|eur|gbp)?\b",
            r"payment\s*details",
            r"thank\s*you",
        ]
    )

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
            kw["statement_header_keywords"] = list(rules.table_header_keywords)
            kw["invoice_header_keywords"] = list(rules.table_header_keywords)
        if getattr(rules, "row_start_pattern", None):
            kw["month_re"] = rules.row_start_pattern
        if getattr(rules, "table_end_patterns", None):
            kw["table_end_patterns"] = list(rules.table_end_patterns)
        return cls(**kw)


MONEY_RE = re.compile(r"^[\$\€\£\¥\(\-]*\d[\d,]*\.\d{2}[\)\-]*$")
NUMERIC_QTY_RE = re.compile(r"^\d+(?:\.\d{1,4})?$")
FOOTER_RE = re.compile(r"^(continued on next page|page \d+ of \d+|page \d+|\d+ of \d+)$", re.I)


def norm(text: str) -> str:
    """NFKC (expands ligatures, full-width forms), lowercase, collapse whitespace."""
    t = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"\s+", " ", t).strip()


def parse_money(text: str) -> Decimal | None:
    t = text.strip()
    if not MONEY_RE.match(t) and not re.match(r"^-?\d+(?:\.\d{2})$", t):
        return None
    neg = "(" in t or t.endswith("-") or t.lstrip("$€£¥").startswith("-")
    digits = re.sub(r"[^\d.]", "", t)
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

    @property
    def bbox(self) -> list[float]:
        return [self.x0, self.top, self.x1, self.bottom]

    @property
    def box(self) -> list[float]:
        return [self.x0, self.top, self.x1, self.bottom]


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
        self.table_kind: str = "transactions"
        self._w: dict[str, Word] = {}
        self._l: dict[str, Line] = {}
        self._tmp: dict[str, Word] = {}
        self._carry: Decimal | None = None

    @classmethod
    def build(cls, pdf_path: str, params: Params | None = None) -> GeometryIndex:
        ix = cls(params)
        pending: list[tuple[int, list[dict[str, Any]]]] = []
        detected_kinds: list[str] = []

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
                raw_rows, kind = ix._find_rows(lines, pno)
                detected_kinds.append(kind)
                pending.append((pno, raw_rows))

        # Table kind determination
        ix.table_kind = "line_items" if "line_items" in detected_kinds else "transactions"

        ix.columns = ix._cluster_columns(pending, ix.table_kind)
        for pno, raw_rows in pending:
            ix._build_rows(pno, raw_rows, ix.table_kind)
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
            size = median(o.size for o in objs) if objs else 10.0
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

    def _is_statement_row_start(self, ws: list[Word]) -> bool:
        return (
            len(ws) >= 2
            and re.fullmatch(self.p.month_re, ws[0].text) is not None
            and re.fullmatch(r"\d{1,2}", ws[1].text) is not None
        )

    def _find_rows(self, lines: list[Line], pno: int) -> tuple[list[dict[str, Any]], str]:
        wmap = {w.id: w for w in self.words if w.page == pno}

        # 1. Check for statement table header
        stmt_keywords = [norm(kw) for kw in self.p.statement_header_keywords]
        stmt_header_i: int | None = None
        for i, ln in enumerate(lines):
            t = norm(ln.text)
            if stmt_keywords and all(kw in t for kw in stmt_keywords):
                stmt_header_i = i
                break

        if stmt_header_i is not None:
            return self._find_statement_rows(lines, pno, stmt_header_i, wmap), "transactions"

        # 2. Check for invoice table header
        inv_header_i: int | None = None
        inv_matches: list[tuple[int, int]] = []
        for i, ln in enumerate(lines):
            t = norm(ln.text)
            matched = sum(1 for kw in self.p.invoice_header_keywords if kw in t)
            if matched >= 2:
                inv_matches.append((i, matched))

        if inv_matches:
            inv_matches.sort(key=lambda x: x[1], reverse=True)
            inv_header_i = inv_matches[0][0]
            return self._find_invoice_rows(lines, pno, inv_header_i, wmap), "line_items"

        return [], "transactions"

    def _find_statement_rows(
        self, lines: list[Line], pno: int, header_i: int, wmap: dict[str, Word]
    ) -> list[dict[str, Any]]:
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

        starts = [ln for ln in cand if self._is_statement_row_start([wmap[i] for i in ln.word_ids])]
        if not starts:
            return []
        date_x0 = Counter(round(ln.x0) for ln in starts).most_common()
        top_count = date_x0[0][1]
        date_x = min(x for x, c in date_x0 if c == top_count)

        rows: list[dict[str, Any]] = []
        cur: dict[str, Any] | None = None
        for ln in cand:
            ws = [wmap[i] for i in ln.word_ids]
            if self._is_statement_row_start(ws) and abs(ln.x0 - date_x) <= self.p.date_x_tol:
                cur = {"first": ln, "cont": []}
                rows.append(cur)
                tail_text = norm(" ".join(w.text for w in ws[2:])) or ""
                if any(re.search(pat, tail_text) for pat in self.p.table_end_patterns):
                    break
            elif cur is not None and ln.x0 > date_x + self.p.date_x_tol:
                cur["cont"].append(ln)
        return rows

    def _find_invoice_rows(
        self, lines: list[Line], pno: int, header_i: int, wmap: dict[str, Word]
    ) -> list[dict[str, Any]]:
        lines[header_i].region = "table_header"
        for wid in lines[header_i].word_ids:
            wmap[wid].region = "table_header"

        cand: list[Line] = []
        for ln in lines[header_i + 1 :]:
            if ln.region == "furniture":
                break
            cand.append(ln)

        rows: list[dict[str, Any]] = []
        cur: dict[str, Any] | None = None

        for ln in cand:
            t = norm(ln.text)
            # Break if reaching end pattern (e.g. Subtotal, Total, Payment Details)
            if any(re.search(pat, t) for pat in self.p.table_end_patterns):
                break

            ws = [wmap[i] for i in ln.word_ids]
            # An invoice line item typically ends or contains an amount
            has_money = any(MONEY_RE.match(w.text) for w in ws)

            if has_money:
                cur = {"first": ln, "cont": []}
                rows.append(cur)
            elif cur is not None:
                # Continuation line of previous row description
                cur["cont"].append(ln)

        return rows

    # packages/core/src/fidp_core/geometry/geometry_index.py
    # (Replace _cluster_columns and _role_options around lines 375-430)

    def _cluster_columns(
        self, pending: list[tuple[int, list[dict[str, Any]]]], table_kind: str
    ) -> dict[str, Any]:
        xs: list[float] = []
        for _pno, rows in pending:
            for r in rows:
                for wid in r["first"].word_ids:
                    w = self._word_tmp(wid)
                    if MONEY_RE.match(w.text) or (
                        table_kind == "line_items" and NUMERIC_QTY_RE.match(w.text)
                    ):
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

        # Discard sporadic numbers (e.g., "4" in "Thunderbolt 4") that appear only once
        total_rows = sum(len(rows) for _, rows in pending)
        min_cluster_len = 2 if total_rows >= 2 else 1
        filtered_clusters = [c for c in clusters if len(c) >= min_cluster_len]
        if not filtered_clusters:
            filtered_clusters = clusters

        # Invoices and bank statements both have at most 3 numeric columns
        chosen_clusters = sorted(
            sorted(filtered_clusters, key=len, reverse=True)[:3],
            key=lambda c: sum(c) / len(c),
        )
        centers = [round(sum(c) / len(c), 2) for c in chosen_clusters]
        return {
            "centers": centers,
            "counts": [len(c) for c in chosen_clusters],
            "roles": None,
        }

    def _word_tmp(self, wid: str) -> Word:
        if len(self._tmp) != len(self.words):
            self._tmp = {w.id: w for w in self.words}
        return self._tmp[wid]

    def _role_options(self, n: int, table_kind: str) -> list[tuple[str, ...]]:
        if table_kind == "line_items":
            if n == 3:
                return [("qty", "unit_price", "amount")]
            if n == 2:
                return [("qty", "amount"), ("unit_price", "amount")]
            if n == 1:
                return [("amount",)]
            return []

        # Bank statements
        if n == 3:
            return [("withdrawn", "deposited", "balance")]
        if n == 2:
            return [("withdrawn", "balance"), ("deposited", "balance")]
        if n == 1:
            return [("balance",)]
        return []

    def _build_rows(self, pno: int, raw_rows: list[dict[str, Any]], table_kind: str) -> None:
        centers: list[float] = self.columns.get("centers", [])
        best: tuple[int, tuple[str, ...], list[Row]] | None = None
        for roles in self._role_options(len(centers), table_kind):
            rows = self._materialize(pno, raw_rows, centers, roles, table_kind)
            fails = sum(1 for r in rows if r.checks.get("balance_chain") is False)
            if best is None or fails < best[0]:
                best = (fails, roles, rows)
        rows = best[2] if best else self._materialize(pno, raw_rows, [], (), table_kind)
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
        table_kind: str,
    ) -> list[Row]:
        out: list[Row] = []
        for n, rr in enumerate(raw_rows):
            first: Line = rr["first"]
            fw = [self._word_tmp(i) for i in first.word_ids]

            if table_kind == "line_items":
                groups: dict[str, list[Word]] = {
                    "desc": [],
                    "qty": [],
                    "unit_price": [],
                    "amount": [],
                }
                warnings: list[str] = []
                for w in fw:
                    col: str | None = None
                    if centers and (MONEY_RE.match(w.text) or NUMERIC_QTY_RE.match(w.text)):
                        k = min(range(len(centers)), key=lambda i: abs(centers[i] - w.x1))
                        if abs(centers[k] - w.x1) <= self.p.col_assign_tol:
                            col = roles[k] if k < len(roles) else None
                    if col and col in groups:
                        groups[col].append(w)
                    else:
                        groups["desc"].append(w)
                for cl in rr["cont"]:
                    groups["desc"].extend(self._word_tmp(i) for i in cl.word_ids)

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
                for role_name in ("qty", "unit_price", "amount"):
                    if role_name in cells:
                        v = parse_money(cells[role_name].text)
                        if v is not None:
                            values[role_name] = str(v)
                        elif NUMERIC_QTY_RE.match(cells[role_name].text.strip()):
                            values[role_name] = cells[role_name].text.strip()

                allw = [w for ws in groups.values() for w in ws]
                out.append(
                    Row(
                        f"p{pno}r{n}",
                        pno,
                        "line_item",
                        [first.id] + [c.id for c in rr["cont"]],
                        _union([w.box for w in allw]) if allw else first.bbox,
                        [],
                        cells,
                        values,
                        {},
                        warnings,
                    )
                )
            else:
                # Bank statement
                groups = {
                    "date": fw[:2],
                    "desc": [],
                    "withdrawn": [],
                    "deposited": [],
                    "balance": [],
                }
                warnings = []
                for w in fw[2:]:
                    col = None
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
                cells = {}
                for col_name, ws in groups.items():
                    if not ws:
                        continue
                    by_line = {}
                    for w in ws:
                        by_line.setdefault(w.line, []).append(w)
                    cells[col_name] = Cell(
                        " ".join(w.text for w in ws),
                        [w.id for w in ws],
                        [_union([w.box for w in lw]) for lw in by_line.values()],
                    )
                values = {}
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
        if table_kind == "transactions":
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
        if self.table_kind == "line_items":
            items = [r for r in self.rows if r.kind == "line_item"]
            item_sum = sum(
                (Decimal(r.values["amount"]) for r in items if "amount" in r.values), Decimal(0)
            )
            self.checks = {
                "rows": len(self.rows),
                "line_items": len(items),
                "sum_amount": str(item_sum),
            }
            for lv in self.label_values:
                if "total" in lv["label_norm"] or "subtotal" in lv["label_norm"]:
                    self.checks["summary_total_found"] = True
            return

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
