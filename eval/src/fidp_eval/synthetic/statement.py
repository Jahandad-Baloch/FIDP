# eval/src/fidp_eval/synthetic/statement.py
"""Synthetic bank-statement PDF that mimics a real Scotiabank layout, plus its ground truth.

CLI:
    # Generate evaluation dataset in eval/datasets/
    uv run python -m fidp_eval.synthetic.statement eval/datasets

    # Generate core test fixtures
    uv run python -m fidp_eval.synthetic.statement packages/core/tests/fixtures
"""

from __future__ import annotations

import random
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from fidp_contracts.common import utcnow
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.evaluation import (
    EvalCase,
    EvalDataset,
    GroundTruth,
    SyntheticDocSpec,
)
from fidp_contracts.layout import LayoutIndex
from fidp_core.geometry.geometry_index import GeometryIndex
from fidp_core.geometry.layout_adapter import layout_from_geometry_dict
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from fidp_eval.truth import DrawLedger, capture_truth

H = letter[1]
X_DATE, X_DESC = 72, 104
R_WD, R_DEP, R_BAL = 300, 360, 430  # right edges of the three numeric columns

# (date, description line 1, detail line(s), withdrawn, deposited, balance)
ROW = tuple[str, str, list[str], str | None, str | None, str]
P1: list[ROW] = [
    ("Apr 24", "MB-Transfer to", ["Credit Card"], "344.22", None, "2,276.12"),
    ("Apr 28", "Payroll dep.", ["ShawShank Brewing Company"], None, "680.92", "2,957.04"),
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
P2: list[ROW] = [
    ("May 10", "Point of sale purchase", ["Opos 22.60 Chatgpt Subscr+1415879968CAUS"], "31.06", None, "1,053.41"),
    ("May 13", "Point of sale purchase", ["Fpos Old Fashioned Fudge Perth ONCA"], "10.00", None, "1,043.41"),
    ("May 13", "MB-Transfer to", ["Credit Card"], "632.44", None, "410.97"),
    ("May 13", "MB-Transfer to", ["Credit Card"], "100.00", None, "310.97"),
    ("May 15", "Point of sale purchase", ["Fpos Baskin-Robbins 35847Ottawa ONCA"], "12.98", None, "297.99"),
    ("May 15", "Payroll dep.", ["ShawShank Brewing Company"], None, "687.18", "985.17"),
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
        "account_holder": "MR JIMMY SILK",
        "account_number_masked": "90099 01234 58",
        "account_type": "Basic Banking Plus Plan",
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
    c.drawString(R_WD - 38, y, "withdrawn ($)")
    c.drawString(R_DEP - 36, y, "deposited ($)")
    c.drawString(R_BAL - 24, y, "Balance ($)")


def _draw_rows(
    c: canvas.Canvas,
    rows: list[ROW],
    y: float,
    gap_after: int | None = None,
    *,
    ledger: DrawLedger | None = None,
    row_offset: int = 0,
) -> float:
    """Identical drawing to v1; optionally tag every cell into the ledger."""
    c.setFont("Helvetica", 8)
    for i, (d, desc, cont, w, dep, bal) in enumerate(rows):
        p = f"/transactions/{row_offset + i}"
        if ledger:
            ledger.draw(c, X_DATE, y, d, font="Helvetica", size=8, tag=f"{p}/date")
            ledger.draw(c, X_DESC, y, desc, font="Helvetica", size=8, tag=f"{p}/description")
            if w:
                ledger.draw_right(c, R_WD, y, w, font="Helvetica", size=8, tag=f"{p}/withdrawal")
            if dep:
                ledger.draw_right(c, R_DEP, y, dep, font="Helvetica", size=8, tag=f"{p}/deposit")
            ledger.draw_right(c, R_BAL, y, bal, font="Helvetica", size=8, tag=f"{p}/balance")
        else:
            c.drawString(X_DATE, y, d)
            c.drawString(X_DESC, y, desc)
            if w:
                c.drawRightString(R_WD, y, w)
            if dep:
                c.drawRightString(R_DEP, y, dep)
            c.drawRightString(R_BAL, y, bal)
        for line in cont:
            y -= 10
            if ledger:
                ledger.draw(c, X_DESC, y, line, font="Helvetica", size=8, tag=f"{p}/description")
            else:
                c.drawString(X_DESC, y, line)
        y -= 14
        if gap_after == i:
            y -= 12
    return y


def make_pdf_with_ledger(path: str) -> DrawLedger:
    """Byte-identical to v1 make_pdf; records exhaustive truth spans."""
    L = DrawLedger(H)
    c = canvas.Canvas(path, pagesize=letter)
    c.setFont("Helvetica", 8)
    f, s = "Helvetica", 8
    L.draw(c, 20, H - 40, "*000000V11*", font=f, size=s)
    L.draw(c, 20, H - 50, "758501", font=f, size=s)
    L.draw(c, 60, H - 120, "MR JIMMY SILK", font=f, size=s, tag="/account_holder")
    L.draw(c, 60, H - 132, "123 GALAXY AVENUE UNIT 2016", font=f, size=s)
    L.draw(c, 380, H - 132, "Your account number:", font=f, size=s)
    L.draw(c, 60, H - 144, "OTTAWA ON", font=f, size=s)
    L.draw(c, 380, H - 144, "90099 01234 58", font=f, size=s, tag="/account_number_masked")
    plan = "Your Basic Banking Plus Plan"
    L.draw(c, 60, H - 190, plan, font=f, size=s)
    L.mark_subspan(60, H - 190, plan, font=f, size=s, tag="/account_type", tokens=(1, 4))
    L.draw(c, 400, H - 190, "www.scotiabank.com", font=f, size=s, tag="/institution")
    L.draw(c, 60, H - 200, "summary", font=f, size=s)

    summary = [
        ("Opening Balance on April 18, 2023", "$2,620.34", "/opening_balance", "/period_start"),
        ("  Minus total withdrawals", "$3,028.27", "/total_withdrawals", None),
        ("  Plus total deposits", "$1,373.10", "/total_deposits", None),
        ("Closing Balance on May 17, 2023", "$965.17", "/closing_balance", "/period_end"),
    ]
    for i, (lab, val, val_tag, period_tag) in enumerate(summary):
        y = H - 216 - 11 * i
        L.draw(c, X_DATE, y, lab, font=f, size=s)
        if period_tag:
            L.mark_subspan(X_DATE, y, lab, font=f, size=s, tag=period_tag, tokens=(3, 5))
        L.draw_right(c, R_WD, y, val, font=f, size=s, tag=val_tag)

    L.draw(
        c,
        X_DATE,
        H - 270,
        "Here's what happened in your account this statement period",
        font=f,
        size=s,
    )
    _draw_header(c, H - 292)
    c.drawString(X_DATE, H - 306, "Apr 18")
    c.drawString(X_DESC, H - 306, "Opening Balance")
    c.drawRightString(R_BAL, H - 306, "2,620.34")
    _draw_rows(c, P1, H - 320, ledger=L, row_offset=0)
    c.drawString(250, 60, "continued on next page")
    c.drawRightString(560, 40, "Page 1 of 2")
    c.showPage()
    L.next_page()

    c.setFont("Helvetica", 8)
    L.draw(c, X_DATE + 20, H - 80, "MR JIMMY SILK", font=f, size=s)
    L.draw(c, X_DATE + 20, H - 92, "April 18 to May 17, 2023", font=f, size=s)
    L.draw(c, X_DATE + 200, H - 92, "90099 01234 58", font=f, size=s)
    L.draw(c, X_DATE, H - 130, "Here's what happened in your account (continued)", font=f, size=s)
    _draw_header(c, H - 152)
    y = _draw_rows(c, P2, H - 166, gap_after=1, ledger=L, row_offset=len(P1))
    c.setFont("Helvetica", 8)
    c.drawString(X_DATE, y, "May 17")
    c.drawString(X_DESC, y, "Closing Balance")
    c.drawRightString(R_BAL, y, "$965.17")
    c.drawRightString(560, 40, "Page 2 of 2")
    c.save()
    return L


def make_pdf(path: str) -> None:
    make_pdf_with_ledger(path)


def build_statement_eval_case(pdf_path: Path) -> EvalCase:
    """Exhaustive, GeometryIndex-free truth for every non-derived linkable leaf."""
    ledger = make_pdf_with_ledger(str(pdf_path))
    links = capture_truth(pdf_path, ledger)
    extraction = expected_extraction()
    spec = SyntheticDocSpec(
        spec_id="spec_scotiabank_statement",
        document_type=DocumentType.BANK_STATEMENT,
        seed=1,
        n_rows=len(extraction["transactions"]),
        layout_variant="scotiabank_standard",
        duplicate_amount_rate=0.2,
        wrap_rate=0.5,
    )
    return EvalCase(
        case_id="case_scotiabank_1",
        spec=spec,
        pdf_path=pdf_path.name,
        truth=GroundTruth(expected_extraction=extraction, links=links),
    )


# ---------------------------------------------------------------------------
# Parametric hard split: seeded rows, duplicate amounts, wraps, two pages.
# ---------------------------------------------------------------------------
_DESC_POOL = [
    "Point of sale purchase",
    "MB-Transfer to",
    "Error correction",
    "Insurance",
    "Payroll dep.",
    "Withdrawal",
]
_CONT_POOL = [
    "Opos Microsoft*Store Mississaugaonca",
    "Credit Card",
    "ShawShank Brewing Company",
    "Westland Express Insurance",
    "Fpos Thana Markets Ottawa ONCA",
]
_W_POOL = ["1.00", "20.00", "45.50", "132.75", "9.99", "2.00"]
_D_POOL = ["500.00", "1200.00", "680.92"]


def build_hard_statement_case(
    pdf_path: Path,
    *,
    seed: int,
    n_rows: int = 26,
    duplicate_rate: float = 0.3,
    wrap_rate: float = 0.6,
) -> EvalCase:
    rng = random.Random(seed)
    opening = Decimal("5000.00")
    bal = opening
    rows: list[ROW] = []
    txns: list[dict[str, Any]] = []
    tot_w, tot_d = Decimal(0), Decimal(0)
    prev_w: str | None = None
    for i in range(n_rows):
        day = 1 + (i * 27) // max(n_rows, 1)
        date = f"May {day}"
        desc = rng.choice(_DESC_POOL)
        cont = [rng.choice(_CONT_POOL)] if rng.random() < wrap_rate else []
        if rng.random() < 0.2:
            w, dep = None, rng.choice(_D_POOL)
            bal += Decimal(dep)
            tot_d += Decimal(dep)
        else:
            w = prev_w if (prev_w and rng.random() < duplicate_rate) else rng.choice(_W_POOL)
            dep = None
            bal -= Decimal(w)
            tot_w += Decimal(w)
        prev_w = w
        rows.append((date, desc, cont, w, dep, f"{bal:,.2f}"))
        txns.append(
            {
                "date": f"2023-05-{day:02d}",
                "description": " ".join([desc, *cont]),
                "withdrawal": w,
                "deposit": dep,
                "balance": str(bal),
            }
        )

    per_page = (n_rows + 1) // 2
    L = DrawLedger(H)
    c = canvas.Canvas(str(pdf_path), pagesize=letter)
    f, s = "Helvetica", 8
    for page, chunk in enumerate((rows[:per_page], rows[per_page:]), start=1):
        c.setFont(f, s)
        if page == 1:
            # Page-1 furniture sits ABOVE the table (rows start at H-306).
            L.draw(c, 60, H - 120, "MR JIMMY SILK", font=f, size=s, tag="/account_holder")
            L.draw(c, 60, H - 132, "123 GALAXY AVENUE UNIT 2016", font=f, size=s)
            L.draw(c, 380, H - 132, "Your account number:", font=f, size=s)
            L.draw(c, 60, H - 144, "OTTAWA ON", font=f, size=s)
            L.draw(c, 380, H - 144, "90099 01234 58", font=f, size=s, tag="/account_number_masked")
            plan = "Your Basic Banking Plus Plan account"
            L.draw(c, 60, H - 190, plan, font=f, size=s)
            L.mark_subspan(60, H - 190, plan, font=f, size=s, tag="/account_type", tokens=(1, 4))
            L.draw(c, 400, H - 190, "www.scotiabank.com", font=f, size=s, tag="/institution")
            L.draw(c, 60, H - 200, "summary", font=f, size=s)
            for j, (lab, val, tag, ptag) in enumerate(
                [
                    (
                        "Opening Balance on May 1, 2023",
                        f"${opening:,.2f}",
                        "/opening_balance",
                        "/period_start",
                    ),
                    ("  Minus total withdrawals", f"${tot_w:,.2f}", "/total_withdrawals", None),
                    ("  Plus total deposits", f"${tot_d:,.2f}", "/total_deposits", None),
                    (
                        "Closing Balance on May 28, 2023",
                        f"${bal:,.2f}",
                        "/closing_balance",
                        "/period_end",
                    ),
                ]
            ):
                y = H - 216 - 11 * j
                L.draw(c, X_DATE, y, lab, font=f, size=s)
                if ptag:
                    L.mark_subspan(X_DATE, y, lab, font=f, size=s, tag=ptag, tokens=(3, 5))
                L.draw_right(c, R_WD, y, val, font=f, size=s, tag=tag)
            L.draw(
                c,
                X_DATE,
                H - 270,
                "Here's what happened in your account this statement period",
                font=f,
                size=s,
            )
            _draw_header(c, H - 292)
            y0 = H - 306
        else:
            # Page-2 furniture at the TOP (like the gold layout), never inside the row band.
            L.draw(c, X_DATE + 20, H - 80, "MR JIMMY SILK", font=f, size=s)
            L.draw(c, X_DATE + 20, H - 92, "May 1 to May 28, 2023", font=f, size=s)
            L.draw(c, X_DATE + 200, H - 92, "90099 01234 58", font=f, size=s)
            L.draw(
                c,
                X_DATE,
                H - 130,
                "Here's what happened in your account (continued)",
                font=f,
                size=s,
            )
            _draw_header(c, H - 152)
            y0 = H - 166
        _draw_rows(c, chunk, y0, ledger=L, row_offset=0 if page == 1 else per_page)
        c.drawRightString(560, 40, f"Page {page} of 2")
        c.showPage()
        if page == 1:
            L.next_page()
    c.save()

    extraction = {
        "institution": "Scotiabank",
        "account_holder": "MR JIMMY SILK",
        "account_number_masked": "90099 01234 58",
        "account_type": "Basic Banking Plus Plan",
        "currency": "CAD",
        "period_start": "2023-05-01",
        "period_end": "2023-05-28",
        "opening_balance": str(opening),
        "closing_balance": str(bal),
        "total_withdrawals": str(tot_w),
        "total_deposits": str(tot_d),
        "transactions": txns,
    }
    spec = SyntheticDocSpec(
        spec_id=f"spec_hard_stmt_{seed}",
        document_type=DocumentType.BANK_STATEMENT,
        seed=seed,
        n_rows=n_rows,
        layout_variant="hard_parametric",
        duplicate_amount_rate=duplicate_rate,
        wrap_rate=wrap_rate,
    )
    return EvalCase(
        case_id=f"case_hard_stmt_{seed}",
        spec=spec,
        pdf_path=pdf_path.name,
        truth=GroundTruth(expected_extraction=extraction, links=capture_truth(pdf_path, L)),
    )


def build_geometry_index(pdf_path: str | Path) -> GeometryIndex:
    return GeometryIndex.build(str(pdf_path))


def build_layout_index(pdf_path: str | Path, table_kind: str = "transactions") -> LayoutIndex:
    return layout_from_geometry_dict(
        GeometryIndex.build(str(pdf_path)).to_dict(), table_kind=table_kind
    )


def generate_statement_dataset(output_dir: str | Path = "eval/datasets") -> EvalDataset:
    """Gold split: the single Scotiabank-style case (bank_statement_gold.json)."""
    dest = Path(output_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    case = build_statement_eval_case(dest / "synthetic_statement.pdf")
    dataset = EvalDataset(
        dataset_id="ds_bank_statement_gold",
        name="Bank Statement Gold Standard Alignment Benchmark",
        document_type=DocumentType.BANK_STATEMENT,
        version="1.1",
        created_at=utcnow(),
        cases=[case],
    )
    for fname in ("synthetic_statements.json", "bank_statement_gold.json"):
        (dest / fname).write_text(dataset.model_dump_json(indent=2), encoding="utf-8")
    print(f"Generated bank statement gold dataset -> {dest / 'bank_statement_gold.json'}")
    return dataset


def generate_statement_hard_dataset(
    output_dir: str | Path = "eval/datasets", seeds: tuple[int, ...] = (11, 23, 47)
) -> EvalDataset:
    dest = Path(output_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    cases = [
        build_hard_statement_case(dest / f"synthetic_statement_hard_{s}.pdf", seed=s) for s in seeds
    ]
    ds = EvalDataset(
        dataset_id="ds_statement_hard",
        name="Statement Hard Split (parametric)",
        document_type=DocumentType.BANK_STATEMENT,
        version="1.1",
        created_at=utcnow(),
        cases=cases,
    )
    (dest / "statement_hard.json").write_text(ds.model_dump_json(indent=2), encoding="utf-8")
    print(f"Generated {len(cases)} hard statement cases -> {dest / 'statement_hard.json'}")
    return ds


def main(out_dir: str = "eval/datasets") -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if "fixtures" in str(out):
        pdf = out / "synthetic_statement.pdf"
        make_pdf(str(pdf))
        gi = GeometryIndex.build(str(pdf))
        gi.save(str(out / "synthetic_index.json"))
        (out / "synthetic_layout.json").write_text(
            build_layout_index(pdf).model_dump_json(indent=1), encoding="utf-8"
        )
        print(f"wrote {pdf}, synthetic_index.json, and synthetic_layout.json")
    else:
        generate_statement_dataset(out)
        if "--hard" in sys.argv:
            generate_statement_hard_dataset(out)


if __name__ == "__main__":
    target = (
        sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "eval/datasets"
    )
    main(target)
