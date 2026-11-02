# eval/src/fidp_eval/synthetic/invoice.py
"""Synthetic invoice PDF generator and ground-truth benchmark dataset builder."""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import pdfplumber
from fidp_contracts.common import Rect, utcnow
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.evaluation import (
    EvalCase,
    EvalDataset,
    GroundTruth,
    GroundTruthLink,
    SyntheticDocSpec,
)
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

PAGE_W, PAGE_H = letter

# (description, quantity, unit_price, amount, continuation_lines)
InvoiceRowData = tuple[str, str, str, str, list[str]]

DATASET_CONFIGS = [
    {
        "case_id": "case_acme_cloud",
        "filename": "synthetic_invoice_acme.pdf",
        "vendor": "Acme Global Solutions Inc.",
        "invoice_number": "INV-2026-9042",
        "invoice_date": "2026-03-01",
        "due_date": "2026-03-31",
        "currency": "USD",
        "tax_rate": Decimal("0.13"),
        "tax_name": "Tax (13%)",
        "items": [
            (
                "Standard Cloud Compute Instance (c5.large)",
                "2",
                "85.00",
                "170.00",
                ["High-performance vCPU compute nodes", "Region: us-east-1"],
            ),
            (
                "Managed PostgreSQL Database Storage",
                "1",
                "125.50",
                "125.50",
                ["Automated daily backup snapshot retention"],
            ),
            ("Network Bandwidth & Dedicated Egress", "10", "12.00", "120.00", []),
            (
                "DevOps Cloud Architecture Consulting",
                "8",
                "150.00",
                "1200.00",
                ["Infrastructure as Code terraform pipeline review"],
            ),
            ("SSL Certificate & DNS Management", "3", "25.00", "75.00", []),
        ],
    },
    {
        "case_id": "case_techcorp_hardware",
        "filename": "synthetic_invoice_techcorp.pdf",
        "vendor": "TechCorp Hardware Supplies",
        "invoice_number": "TC-884102",
        "invoice_date": "2026-03-05",
        "due_date": "2026-04-05",
        "currency": "CAD",
        "tax_rate": Decimal("0.15"),
        "tax_name": "HST (15%)",
        "items": [
            (
                "Ergonomic Dual-Arm Monitor Stand",
                "4",
                "79.99",
                "319.96",
                ["Heavy-duty aluminum construction", "VESA 75/100 compatible"],
            ),
            ("Mechanical Keyboard (Silent Red Switches)", "5", "110.00", "550.00", []),
            (
                "USB-C Dual 4K Display Docking Station",
                "3",
                "185.00",
                "555.00",
                ["100W Power Delivery pass-through"],
            ),
            ("Braided Thunderbolt 4 Cable (2m)", "8", "32.50", "260.00", []),
        ],
    },
    {
        "case_id": "case_nordic_logistics",
        "filename": "synthetic_invoice_nordic.pdf",
        "vendor": "Nordic Logistics & Freight Oy",
        "invoice_number": "NL-2026-0119",
        "invoice_date": "2026-03-10",
        "due_date": "2026-04-10",
        "currency": "EUR",
        "tax_rate": Decimal("0.24"),
        "tax_name": "ALV / VAT (24%)",
        "items": [
            (
                "Intermodal Freight Transport Helsinki-Stockholm",
                "1",
                "1450.00",
                "1450.00",
                ["Container ID: MSCU-992182-4", "Temperature controlled cargo"],
            ),
            ("Customs Clearance & Documentation Processing", "1", "220.00", "220.00", []),
            ("Secure Bonded Warehouse Storage (5 Days)", "5", "45.00", "225.00", []),
        ],
    },
]


def _r(v: float) -> float:
    return round(float(v), 2)


def _union_boxes(words: list[dict[str, Any]]) -> Rect:
    return (
        _r(min(w["x0"] for w in words)),
        _r(min(w["top"] for w in words)),
        _r(max(w["x1"] for w in words)),
        _r(max(w["bottom"] for w in words)),
    )


def make_invoice_pdf(
    path: str | Path, config: dict[str, Any]
) -> tuple[dict[str, Any], list[GroundTruthLink]]:
    c = canvas.Canvas(str(path), pagesize=letter)

    vendor_name = config["vendor"]
    invoice_number = config["invoice_number"]
    invoice_date = config["invoice_date"]
    due_date = config["due_date"]
    currency = config["currency"]
    tax_rate = config["tax_rate"]
    tax_label = config["tax_name"]
    items: list[InvoiceRowData] = config["items"]

    subtotal_dec = sum((Decimal(it[3]) for it in items), Decimal(0))
    tax_dec = (subtotal_dec * tax_rate).quantize(Decimal("0.01"))
    total_dec = subtotal_dec + tax_dec

    subtotal_str = f"{subtotal_dec:.2f}"
    tax_str = f"{tax_dec:.2f}"
    total_str = f"{total_dec:.2f}"

    # Header section
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, PAGE_H - 50, vendor_name)
    c.setFont("Helvetica", 9)
    c.drawString(50, PAGE_H - 65, "Corporate Headquarters, Commercial District")
    c.drawString(50, PAGE_H - 77, "Financial Accounts Department")

    # Invoice Metadata (Right Block)
    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(PAGE_W - 50, PAGE_H - 50, "INVOICE")

    c.setFont("Helvetica", 9)
    c.drawString(380, PAGE_H - 75, "Invoice #:")
    c.drawString(460, PAGE_H - 75, invoice_number)
    c.drawString(380, PAGE_H - 89, "Invoice Date:")
    c.drawString(460, PAGE_H - 89, invoice_date)
    c.drawString(380, PAGE_H - 103, "Due Date:")
    c.drawString(460, PAGE_H - 103, due_date)

    # Table Header
    y_table = PAGE_H - 145
    c.setFont("Helvetica-Bold", 9)
    c.drawString(50, y_table, "Description")
    c.drawRightString(340, y_table, "Quantity")
    c.drawRightString(430, y_table, "Unit Price")
    c.drawRightString(540, y_table, "Amount")

    c.setLineWidth(0.5)
    c.line(50, y_table - 4, 540, y_table - 4)

    curr_y = y_table - 18
    extraction_line_items = []

    for desc, qty, unit_price, amt, cont in items:
        c.setFont("Helvetica", 9)
        c.drawString(50, curr_y, desc)
        c.drawRightString(340, curr_y, qty)
        c.drawRightString(430, curr_y, f"${unit_price}")
        c.drawRightString(540, curr_y, f"${amt}")

        sub_y = curr_y
        for cont_line in cont:
            sub_y -= 11
            c.setFont("Helvetica", 8)
            c.drawString(60, sub_y, cont_line)

        extraction_line_items.append(
            {
                "description": " ".join([desc, *cont]),
                "quantity": qty,
                "unit_price": unit_price,
                "amount": amt,
            }
        )
        curr_y = sub_y - 14

    # Summary Section (Subtotal, Tax, Total)
    c.setLineWidth(0.5)
    c.line(360, curr_y, 540, curr_y)
    curr_y -= 16

    c.setFont("Helvetica", 9)
    c.drawString(380, curr_y, "Subtotal:")
    c.drawRightString(540, curr_y, f"${subtotal_str}")

    curr_y -= 14
    c.drawString(380, curr_y, f"{tax_label}:")
    c.drawRightString(540, curr_y, f"${tax_str}")

    curr_y -= 16
    c.setFont("Helvetica-Bold", 10)
    c.drawString(380, curr_y, "Total Due:")
    c.drawRightString(540, curr_y, f"${total_str}")

    c.save()

    # Ground truth links from rendered PDF words
    links: list[GroundTruthLink] = []
    with pdfplumber.open(str(path)) as pdf:
        words = pdf.pages[0].extract_words(x_tolerance=1, y_tolerance=3, extra_attrs=["size"])

        # Vendor words
        vendor_tokens = vendor_name.split()
        v_words = [
            w
            for w in words
            if w["top"] < 70 and w["x0"] < 300 and any(t in w["text"] for t in vendor_tokens)
        ]
        if v_words:
            links.append(
                GroundTruthLink(pointer="/vendor_name", page=1, rects=[_union_boxes(v_words)])
            )

        # Invoice number
        inv_words = [w for w in words if invoice_number in w["text"]]
        if inv_words:
            links.append(
                GroundTruthLink(pointer="/invoice_number", page=1, rects=[_union_boxes(inv_words)])
            )

        # Dates
        d_words = [w for w in words if invoice_date in w["text"]]
        if d_words:
            links.append(
                GroundTruthLink(pointer="/invoice_date", page=1, rects=[_union_boxes(d_words)])
            )

        due_words = [w for w in words if due_date in w["text"]]
        if due_words:
            links.append(
                GroundTruthLink(pointer="/due_date", page=1, rects=[_union_boxes(due_words)])
            )

        # Totals
        sub_words = [w for w in words if subtotal_str in w["text"].replace(",", "")]
        if sub_words:
            links.append(
                GroundTruthLink(pointer="/subtotal", page=1, rects=[_union_boxes(sub_words)])
            )

        tax_words = [w for w in words if tax_str in w["text"].replace(",", "")]
        if tax_words:
            links.append(
                GroundTruthLink(pointer="/tax_total", page=1, rects=[_union_boxes(tax_words)])
            )

        tot_words = [w for w in words if total_str in w["text"].replace(",", "")]
        if tot_words:
            links.append(GroundTruthLink(pointer="/total", page=1, rects=[_union_boxes(tot_words)]))

        # Table rows
        header_top_canonical = PAGE_H - y_table
        table_words = [
            w
            for w in words
            if w["top"] > header_top_canonical + 5 and w["top"] < (PAGE_H - curr_y - 20)
        ]

        for idx, (desc, qty, unit_price, amt, cont) in enumerate(items):
            desc_tokens = [w for w in desc.split() if len(w) > 2] + [
                w for line in cont for w in line.split() if len(w) > 2
            ]
            d_ws = [w for w in table_words if any(t in w["text"] for t in desc_tokens)]
            if d_ws:
                by_line: dict[int, list[dict[str, Any]]] = {}
                for w in d_ws:
                    by_line.setdefault(round(w["top"] / 9), []).append(w)
                links.append(
                    GroundTruthLink(
                        pointer=f"/line_items/{idx}/description",
                        page=1,
                        rects=[_union_boxes(l_ws) for l_ws in by_line.values()],
                    )
                )

            amt_ws = [w for w in table_words if amt in w["text"].replace(",", "") and w["x0"] > 450]
            if amt_ws:
                links.append(
                    GroundTruthLink(
                        pointer=f"/line_items/{idx}/amount", page=1, rects=[_union_boxes(amt_ws)]
                    )
                )

            qty_ws = [w for w in table_words if w["text"] == qty and 300 < w["x0"] < 360]
            if qty_ws:
                links.append(
                    GroundTruthLink(
                        pointer=f"/line_items/{idx}/quantity", page=1, rects=[_union_boxes(qty_ws)]
                    )
                )

            up_ws = [
                w
                for w in table_words
                if unit_price in w["text"].replace(",", "") and 370 < w["x0"] < 450
            ]
            if up_ws:
                links.append(
                    GroundTruthLink(
                        pointer=f"/line_items/{idx}/unit_price", page=1, rects=[_union_boxes(up_ws)]
                    )
                )

    extraction: dict[str, Any] = {
        "vendor_name": vendor_name,
        "invoice_number": invoice_number,
        "invoice_date": invoice_date,
        "due_date": due_date,
        "currency": currency,
        "subtotal": subtotal_str,
        "tax_total": tax_str,
        "total": total_str,
        "line_items": extraction_line_items,
    }

    return extraction, links


def build_synthetic_invoice_case(pdf_path: Path, config: dict[str, Any] | None = None) -> EvalCase:
    cfg = config or DATASET_CONFIGS[0]
    extraction, links = make_invoice_pdf(pdf_path, cfg)
    case_id_str = str(cfg["case_id"])
    spec = SyntheticDocSpec(
        spec_id=f"spec_{case_id_str}",
        document_type=DocumentType.INVOICE,
        seed=42,
        n_rows=len(extraction["line_items"]),
        layout_variant=case_id_str,
        duplicate_amount_rate=0.2,
        wrap_rate=0.5,
    )
    truth = GroundTruth(expected_extraction=extraction, links=links)
    return EvalCase(
        case_id=case_id_str,
        spec=spec,
        pdf_path=pdf_path.name,
        truth=truth,
    )


def generate_invoice_dataset(output_dir: str | Path = "eval/datasets") -> EvalDataset:
    """Generate all synthetic invoice PDFs and the EvalDataset JSON file."""
    dest = Path(output_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)

    cases: list[EvalCase] = []
    for cfg in DATASET_CONFIGS:
        filename_str = str(cfg["filename"])
        pdf_path = dest / filename_str
        case = build_synthetic_invoice_case(pdf_path, cfg)
        cases.append(case)

    dataset = EvalDataset(
        dataset_id="ds_synthetic_invoices_v1",
        name="Synthetic Invoice Alignment & Line-Item Benchmark",
        document_type=DocumentType.INVOICE,
        version="1.0",
        created_at=utcnow(),
        cases=cases,
    )

    dataset_json_path = dest / "synthetic_invoices.json"
    dataset_json_path.write_text(dataset.model_dump_json(indent=2), encoding="utf-8")
    gold_json_path = dest / "invoice_gold.json"
    gold_json_path.write_text(dataset.model_dump_json(indent=2), encoding="utf-8")
    print(f"Generated {len(cases)} invoice cases -> {dataset_json_path}")
    return dataset


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "eval/datasets"
    generate_invoice_dataset(out)
