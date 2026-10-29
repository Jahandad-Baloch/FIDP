# FILE: eval/src/fidp_eval/synthetic/statement.py
"""Synthetic bank-statement PDF that mimics a real Scotiabank layout, plus its ground truth.

The layout reproduces the hard cases seen in real statements: side-by-side blocks, right-aligned
amount columns whose headers are NOT aligned with the numbers, wrapped descriptions, a blank
gap between rows, a repeated page-2 header and a footer.

CLI (writes the PDF, the geometry-index JSON, and the wire layout-index JSON):

    uv run python -m fidp_eval.synthetic.statement packages/core/tests/fixtures
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from fidp_contracts.layout import LayoutIndex
from fidp_core.geometry.geometry_index import GeometryIndex
from fidp_core.geometry.layout_adapter import layout_from_geometry_dict
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

H = letter[1]
X_DATE, X_DESC = 72, 104
R_WD, R_DEP, R_BAL = 300, 360, 430  # right edges of the three numeric columns

# (date, description line 1, detail line(s), withdrawn, deposited, balance)
Row = tuple[str, str, list[str], str | None, str | None, str]
P1: list[Row] = [
    ("Apr 24", "MB-Transfer to", ["Credit Card"], "344.22", None, "2,276.12"),
    ("Apr 28", "Payroll dep.", ["University of Ottawa"], None, "680.92", "2,957.04"),
    ("May 1", "Withdrawal", ["27972792 Free Interac E-Transfer"], "1,300.00", None, "1,657.04"),
    ("May 1", "MB-Transfer to", ["Credit Card"], "500.00", None, "1,157.04"),
    ("May 1", "Point of sale purchase", ["Opos Microsoft*Store 425-7038358ONCA"], "2.00", None, "1,155.04"),
    ("May 1", "Point of sale purchase", ["Opos Microsoft*Store Mississaugaonca"], "1.00", None, "1,154.04"),
    ("May 1", "Error correction", ["Opos Microsoft*Store Mississaugaonca"], None, "1.00", "1,155.04"),
    ("May 1", "Error correction", ["Opos Microsoft msbill.inf425-7038358 CA"], None, "2.00", "1,157.04"),
    ("May 1", "Insurance", ["Westland Express Insurance"], "20.12", None, "1,136.92"),
    ("May 4", "Point of sale purchase", ["Fpos Oct-Confederation- Lyottawa ONCA"], "20.00", None, "1,116.92"),
    ("May 8", "Point of sale purchase", ["Fpos Thana Markets Ottawa ONCA"], "32.45", None, "1,084.47"),
]  # fmt: skip
P2: list[Row] = [
    ("May 10", "Point of sale purchase", ["Opos 22.60 Chatgpt Subscr+1415879968CAUS"], "31.06", None, "1,053.41"),
    ("May 13", "Point of sale purchase", ["Fpos Old Fashioned Fudge Perth ONCA"], "10.00", None, "1,043.41"),
    ("May 13", "MB-Transfer to", ["Credit Card"], "632.44", None, "410.97"),
    ("May 13", "MB-Transfer to", ["Credit Card"], "100.00", None, "310.97"),
    ("May 15", "Point of sale purchase", ["Fpos Baskin-Robbins 35847Ottawa ONCA"], "12.98", None, "297.99"),
    ("May 15", "Payroll dep.", ["University of Ottawa"], None, "687.18", "985.17"),
    ("May 16", "Point of sale purchase", ["Opos Microsoft*Store Mississaugaonca"], "1.00", None, "984.17"),
    ("May 16", "Error correction", ["Opos Microsoft*Store Mississaugaonca"], None, "1.00", "985.17"),
    ("May 16", "Point of sale purchase", ["Opos Microsoft*Store Mississaugaonca"], "1.00", None, "984.17"),
    ("May 16", "Error correction", ["Opos Microsoft*Store Mississaugaonca"], None, "1.00", "985.17"),
    ("May 17", "Point of sale purchase", ["Opos Presto Webl Toronto ONCA"], "20.00", None, "965.17"),
]  # fmt: skip

MONTH = {"Apr": 4, "May": 5}


def _dec(s: str | None) -> str | None:
    return str(Decimal(s.replace(",", ""))) if s else None


def expected_rows() -> list[tuple[str, str | None, str | None, str]]:
    """Geometry ground truth per table row: (kind, withdrawn, deposited, balance), in order."""
    rows: list[tuple[str, str | None, str | None, str]] = [
        ("opening_balance", None, None, "2620.34")
    ]
    rows += [("txn", _dec(w), _dec(d), str(Decimal(b.replace(",", "")))) for *_, w, d, b in P1 + P2]
    rows.append(("closing_balance", None, None, "965.17"))
    return rows


def expected_key_values() -> list[tuple[str, str, str]]:
    """Geometry ground truth for non-table summary pairs: (id, label_norm, value)."""
    return [
        ("p1kv0", "opening balance on april 18 2023", "2620.34"),
        ("p1kv1", "minus total withdrawals", "3028.27"),
        ("p1kv2", "plus total deposits", "1373.10"),
        ("p1kv3", "closing balance on may 17 2023", "965.17"),
    ]


def expected_extraction() -> dict[str, Any]:
    """Target JSON extraction corresponding to the synthetic statement."""
    txns = []
    for d, desc, cont, w, dep, bal in P1 + P2:
        mon, day = d.split()
        txns.append(
            {
                "date": f"2023-{MONTH[mon]:02d}-{int(day):02d}",
                "description": " ".join([desc, *cont]),
                "withdrawal": _dec(w),
                "deposit": _dec(dep),
                "balance": _dec(bal),
            }
        )
    return {
        "institution": "Scotiabank",
        "account_holder": "MR JAHANDAD JAHANDAD",
        "account_number_masked": "90266 03346 85",
        "account_type": "Student Banking Advantage Plan",
        "currency": "CAD",
        "period_start": "2023-04-18",
        "period_end": "2023-05-17",
        "opening_balance": "2620.34",
        "closing_balance": "965.17",
        "total_withdrawals": "3028.27",
        "total_deposits": "1373.10",
        "transactions": txns,
    }


def _draw_header(c: canvas.Canvas, y: float) -> None:
    c.setFont("Helvetica", 8)
    c.drawString(R_WD - 40, y + 11, "Amounts")
    c.drawString(R_DEP - 40, y + 11, "Amounts")
    c.drawString(X_DATE, y, "Date")
    c.drawString(X_DESC, y, "Transactions")
    c.drawString(R_WD - 38, y, "withdrawn ($)")  # deliberately not aligned with the numbers
    c.drawString(R_DEP - 36, y, "deposited ($)")
    c.drawString(R_BAL - 24, y, "Balance ($)")


def _draw_rows(c: canvas.Canvas, rows: list[Row], y: float, gap_after: int | None = None) -> float:
    c.setFont("Helvetica", 8)
    for i, (d, desc, cont, w, dep, bal) in enumerate(rows):
        c.drawString(X_DATE, y, d)
        c.drawString(X_DESC, y, desc)
        if w:
            c.drawRightString(R_WD, y, w)
        if dep:
            c.drawRightString(R_DEP, y, dep)
        c.drawRightString(R_BAL, y, bal)
        for line in cont:
            y -= 10
            c.drawString(X_DESC, y, line)
        y -= 14
        if gap_after == i:
            y -= 12  # stray blank gap (seen on page 2)
    return y


def make_pdf(path: str) -> None:
    """Write the two-page synthetic statement to `path`."""
    c = canvas.Canvas(path, pagesize=letter)
    # ---- page 1
    c.setFont("Helvetica", 8)
    c.drawString(20, H - 40, "*000000V11*")
    c.drawString(20, H - 50, "758501")
    c.drawString(60, H - 120, "MR JAHANDAD JAHANDAD")
    c.drawString(60, H - 132, "170 LEES AVENUE UNIT 2016")
    c.drawString(380, H - 132, "Your account number:")  # same y-band, different block
    c.drawString(60, H - 144, "OTTAWA ON")
    c.drawString(380, H - 144, "90266 03346 85")
    c.drawString(60, H - 190, "Your Student Banking Advantage Plan account")
    c.drawString(400, H - 190, "www.scotiabank.com")
    c.drawString(60, H - 200, "summary")
    summary = [
        ("Opening Balance on April 18, 2023", "$2,620.34"),
        ("  Minus total withdrawals", "$3,028.27"),
        ("  Plus total deposits", "$1,373.10"),
        ("Closing Balance on May 17, 2023", "$965.17"),
    ]
    for i, (lab, val) in enumerate(summary):
        c.drawString(X_DATE, H - 216 - 11 * i, lab)
        c.drawRightString(R_WD, H - 216 - 11 * i, val)
    c.drawString(X_DATE, H - 270, "Here's what happened in your account this statement period")
    _draw_header(c, H - 292)
    c.drawString(X_DATE, H - 306, "Apr 18")
    c.drawString(X_DESC, H - 306, "Opening Balance")
    c.drawRightString(R_BAL, H - 306, "2,620.34")
    _draw_rows(c, P1, H - 320)
    c.drawString(250, 60, "continued on next page")
    c.drawRightString(560, 40, "Page 1 of 2")
    c.showPage()
    # ---- page 2
    c.setFont("Helvetica", 8)
    c.drawString(X_DATE + 20, H - 80, "MR JAHANDAD JAHANDAD")
    c.drawString(X_DATE + 20, H - 92, "April 18 to May 17, 2023")
    c.drawString(X_DATE + 200, H - 92, "90266 03346 85")
    c.drawString(X_DATE, H - 130, "Here's what happened in your account (continued)")
    _draw_header(c, H - 152)
    y = _draw_rows(c, P2, H - 166, gap_after=1)
    c.setFont("Helvetica", 8)
    c.drawString(X_DATE, y, "May 17")
    c.drawString(X_DESC, y, "Closing Balance")
    c.drawRightString(R_BAL, y, "$965.17")
    c.drawRightString(560, 40, "Page 2 of 2")
    c.save()


def build_geometry_index(pdf_path: str | Path) -> GeometryIndex:
    """Build and return a GeometryIndex for the given PDF path."""
    return GeometryIndex.build(str(pdf_path))


def build_layout_index(pdf_path: str | Path, table_kind: str = "transactions") -> LayoutIndex:
    """Build a GeometryIndex and convert it into a wire LayoutIndex."""
    gi = GeometryIndex.build(str(pdf_path))
    return layout_from_geometry_dict(gi.to_dict(), table_kind=table_kind)


def main(out_dir: str = "packages/core/tests/fixtures") -> None:
    """Write synthetic_statement.pdf, synthetic_index.json, and synthetic_layout.json into `out_dir`."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pdf = out / "synthetic_statement.pdf"
    make_pdf(str(pdf))

    # 1. GeometryIndex (internal format with ref, snake_case word_ids, and typed containers)
    gi = GeometryIndex.build(str(pdf))
    gi.save(str(out / "synthetic_index.json"))

    # 2. LayoutIndex (public wire contract format with LayoutWord.ref and KeyValue.id)
    layout = layout_from_geometry_dict(gi.to_dict())
    (out / "synthetic_layout.json").write_text(layout.model_dump_json(indent=1), encoding="utf-8")

    print(f"wrote {pdf}, synthetic_index.json, and synthetic_layout.json")


if __name__ == "__main__":
    main(*sys.argv[1:2])
