# FILE: packages/core/src/fidp_core/aligner/rows.py
"""Array alignment: pair JSON items with table rows by monotone sequence alignment (DP), then
link each field to the row's cell. Solves "the same amount appears five times"."""

from dataclasses import dataclass, field
from typing import Any

from fidp_contracts.alignment import AlignerConfig, ArrayBinding, FieldBinding
from fidp_contracts.layout import TableRow
from fidp_contracts.provenance import LinkStatus

from .forms import (
    amounts_equal,
    date_match,
    id_similarity,
    parse_amount,
    parse_partial_date,
    text_similarity,
    to_date,
    to_decimal,
)
from .view import LayoutView


# ---- field-level comparison
def parse_json_value(ftype: str, v: Any) -> Any:
    if v is None:
        return None
    return {"amount": to_decimal, "date": to_date}.get(ftype, str)(v)


def parse_cell_text(ftype: str, text: str, cfg: AlignerConfig) -> Any:
    if ftype == "amount":
        return parse_amount(text, cfg.amount)
    if ftype == "date":
        return parse_partial_date(text, cfg.date)
    return text


def pair_score(ftype: str, jp: Any, cp: Any, cfg: AlignerConfig) -> float:
    """0..1 similarity between a parsed JSON value and a parsed cell value."""
    if jp is None or cp is None:
        return 0.0
    if ftype == "amount":
        return 1.0 if amounts_equal(jp, cp, cfg.amount) else 0.0
    if ftype == "date":
        return 1.0 if date_match(cp, jp)[0] else 0.0
    if ftype == "id":
        return id_similarity(jp, cp)
    return text_similarity(jp, cp)


def cell_score(fb: FieldBinding, jv: Any, text: str, cfg: AlignerConfig) -> float:
    return pair_score(
        fb.type, parse_json_value(fb.type, jv), parse_cell_text(fb.type, text, cfg), cfg
    )


# ---- results
@dataclass
class FieldResult:
    status: LinkStatus
    confidence: float | None
    word_ids: list[str] = field(default_factory=list)
    note: str | None = None


@dataclass
class ItemResult:
    index: int
    row: TableRow | None = None
    score: float = 0.0
    fields: dict[str, FieldResult] = field(default_factory=dict)
    twin: bool = False
    out_of_order: bool = False


# ---- matrix + DP
def _evidence_lines(evidence: dict[str, list[str]], base: str, i: int) -> set[str]:
    key = f"{base}/{i}"
    out: set[str] = set()
    for ptr, lines in evidence.items():
        if ptr == key or ptr.startswith(key + "/"):
            out.update(lines)
    return out


def score_matrix(
    items: list[dict[str, Any]],
    rows: list[TableRow],
    binding: ArrayBinding,
    cfg: AlignerConfig,
    evidence: dict[str, list[str]],
) -> list[list[float]]:
    fields = binding.fields
    jp = [{f: parse_json_value(fb.type, it.get(f)) for f, fb in fields.items()} for it in items]
    cp = [
        {
            f: (
                parse_cell_text(fb.type, r.cells[fb.role].text, cfg) if fb.role in r.cells else None
            )
            for f, fb in fields.items()
        }
        for r in rows
    ]
    S = []
    for i, _it in enumerate(items):
        ev = _evidence_lines(evidence, binding.pointer, i)
        line = []
        for j, r in enumerate(rows):
            num = den = 0.0
            for f, fb in fields.items():
                a, b = jp[i][f], cp[j][f]
                if a is None and b is None:
                    continue  # field absent on both sides
                w = cfg.weights.weight(fb.role, fb.type, fb.weight)
                den += w
                num += w * pair_score(fb.type, a, b, cfg)  # missing on one side scores 0
            s = num / den if den else 0.0
            if ev and ev.intersection(r.line_ids):
                s += cfg.weights.evidence_boost
            line.append(s)
        S.append(line)
    return S


def monotone_match(S: list[list[float]], thr: float) -> dict[int, int]:
    """Max-sum monotone matching; pairs below `thr` are never matched. item i -> row j."""
    n, m = len(S), (len(S[0]) if S else 0)
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            best = max(dp[i - 1][j], dp[i][j - 1])
            if S[i - 1][j - 1] >= thr:
                best = max(best, dp[i - 1][j - 1] + S[i - 1][j - 1])
            dp[i][j] = best
    out, i, j = {}, n, m
    while i > 0 and j > 0:
        s = S[i - 1][j - 1]
        if s >= thr and abs(dp[i][j] - (dp[i - 1][j - 1] + s)) < 1e-9:
            out[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif abs(dp[i][j] - dp[i - 1][j]) < 1e-9:
            i -= 1
        else:
            j -= 1
    return out


# ---- field linking
def _confidence(
    status: LinkStatus,
    sim: float,
    row_score: float,
    item: ItemResult,
    cfg: AlignerConfig,
) -> float:
    if status == LinkStatus.EXACT:
        c = 0.97 + 0.03 * min(1.0, row_score)
        if item.twin:
            c = min(c, cfg.twin_confidence_cap)
    else:
        c = max(0.2, min(0.9, sim * 0.9)) if sim else 0.3
    return round(c * (0.85 if item.out_of_order else 1.0), 4)


def link_fields(
    item_json: dict[str, Any],
    res: ItemResult,
    binding: ArrayBinding,
    cfg: AlignerConfig,
) -> None:
    row = res.row
    for f, fb in binding.fields.items():
        jv = item_json.get(f)
        if jv is None:
            continue
        if row is None:
            res.fields[f] = FieldResult(LinkStatus.UNLINKED, None, [], "no matching row in layout")
            continue

        cell = row.cells.get(fb.role)
        # If cell is missing OR marked empty, treat as an unfilled cell
        if cell is None or getattr(cell, "empty", False) or not cell.text.strip():
            alt = _swap_candidate(item_json, f, fb, row, binding, cfg)
            res.fields[f] = alt or FieldResult(
                LinkStatus.UNLINKED, None, [], f"row has no '{fb.role}' cell"
            )
            continue

        sim = cell_score(fb, jv, cell.text, cfg)
        exact = sim >= (cfg.exact_text if fb.type in ("text", "id") else 1.0)
        status = LinkStatus.EXACT if exact else LinkStatus.FUZZY
        note = (
            None
            if exact
            else (
                f"value differs: pdf={cell.text!r}"
                if fb.type in ("amount", "date")
                else f"text similarity {sim:.2f}"
            )
        )
        res.fields[f] = FieldResult(
            status, _confidence(status, sim, res.score, res, cfg), list(cell.word_ids), note
        )


def _swap_candidate(
    item_json: dict[str, Any],
    f: str,
    fb: FieldBinding,
    row: TableRow,
    binding: ArrayBinding,
    cfg: AlignerConfig,
) -> FieldResult | None:
    """JSON says 'deposit 344.22' but the row has it in the withdrawn column -> flag a likely swap."""
    if fb.type != "amount":
        return None
    for f2, fb2 in binding.fields.items():
        if f2 == f or fb2.type != "amount" or fb2.role not in row.cells:
            continue

        target_cell = row.cells[fb2.role]
        if getattr(target_cell, "empty", False) or not target_cell.text.strip():
            continue

        if item_json.get(f2) is None and cell_score(fb, item_json[f], target_cell.text, cfg) == 1.0:
            return FieldResult(
                LinkStatus.FUZZY,
                0.4,
                list(target_cell.word_ids),
                f"value found in '{fb2.role}' column instead (possible column swap)",
            )
    return None


# ---- entry point
def align_array(
    view: LayoutView,
    binding: ArrayBinding,
    items: list[dict[str, Any]],
    cfg: AlignerConfig,
    evidence: dict[str, list[str]] | None = None,
) -> tuple[list[ItemResult], list[str]]:
    evidence = evidence or {}
    table = view.table(binding.table_kind)
    rows = [r for r in (table.rows if table else []) if r.kind in binding.row_kinds]
    results = [ItemResult(i) for i in range(len(items))]
    if not items or not rows:
        for r_, it in zip(results, items, strict=True):
            link_fields(it, r_, binding, cfg)
        return results, [r.id for r in rows]

    S = score_matrix(items, rows, binding, cfg, evidence)
    pairs = monotone_match(S, cfg.min_row_score)

    # second pass: items the monotone DP skipped may still match an unused row out of order
    used = set(pairs.values())
    loose = sorted(
        (
            (S[i][j], i, j)
            for i in range(len(items))
            if i not in pairs
            for j in range(len(rows))
            if j not in used and S[i][j] >= cfg.out_of_order_min
        ),
        reverse=True,
    )
    ooo: set[int] = set()
    for _s, i, j in loose:
        if i not in pairs and j not in used:
            pairs[i] = j
            used.add(j)
            ooo.add(i)

    for i, j in pairs.items():
        r_ = results[i]
        r_.row, r_.score, r_.out_of_order = rows[j], S[i][j], i in ooo
        r_.twin = any(k != j and S[i][k] >= S[i][j] - 1e-9 for k in range(len(rows)))
    for r_, it in zip(results, items, strict=True):
        link_fields(it, r_, binding, cfg)
    missing = [rows[j].id for j in range(len(rows)) if j not in used]
    return results, missing
