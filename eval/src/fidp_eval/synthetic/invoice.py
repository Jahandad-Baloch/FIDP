# eval/src/fidp_eval/synthetic/invoice.py
"""Synthetic invoice PDFs + ledger-based ground truth (no substring matching).

Public API preserved: DATASET_CONFIGS, make_invoice_pdf, build_synthetic_invoice_case,
generate_invoice_dataset. New: HARD_CONFIGS, generate_invoice_hard_dataset.
"""

from __future__ import annotations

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
    GroundTruthLink,
    SyntheticDocSpec,
)
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from fidp_eval.truth import DrawLedger, capture_truth

PAGE_W, PAGE_H = letter
InvoiceRowData = tuple[str, str, str, str, list[str]]

DATASET_CONFIGS: list[dict[str, Any]] = [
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

# Hard split: twin-row stress (identical qty/price/amount) and heavy wrapping.
HARD_CONFIGS: list[dict[str, Any]] = [
    {
        "case_id": "case_twin_amounts",
        "filename": "synthetic_invoice_twins.pdf",
        "vendor": "Uniform Services LLC",
        "invoice_number": "US-000111",
        "invoice_date": "2026-04-01",
        "due_date": "2026-05-01",
        "currency": "USD",
        "tax_rate": Decimal("0.10"),
        "tax_name": "Tax (10%)",
        "items": [
            (f"Managed Endpoint License Seat {i}", "1", "45.00", "45.00", []) for i in range(6)
        ],
    },
    {
        "case_id": "case_heavy_wrap",
        "filename": "synthetic_invoice_wrap.pdf",
        "vendor": "Verbose Consulting Group",
        "invoice_number": "VC-777001",
        "invoice_date": "2026-04-15",
        "due_date": "2026-05-15",
        "currency": "GBP",
        "tax_rate": Decimal("0.20"),
        "tax_name": "VAT (20%)",
        "items": [
            (
                f"Advisory Workstream {i}",
                "2",
                "310.00",
                "620.00",
                [
                    f"Phase {i} discovery workshops and stakeholder interviews",
                    f"Deliverable {i} architecture decision records",
                    f"Reference PO-2026-{i:04d} cost centre CC-{i}",
                ],
            )
            for i in range(4)
        ],
    },
]


def make_invoice_pdf(
    path: str | Path, config: dict[str, Any]
) -> tuple[dict[str, Any], list[GroundTruthLink]]:
    """Draw the invoice (byte-identical layout to v1) and capture ledger truth."""
    L = DrawLedger(PAGE_H)
    c = canvas.Canvas(str(path), pagesize=letter)
    items: list[InvoiceRowData] = config["items"]
    subtotal = sum((Decimal(it[3]) for it in items), Decimal(0))
    tax = (subtotal * config["tax_rate"]).quantize(Decimal("0.01"))
    total = subtotal + tax
    sub_s, tax_s, tot_s = f"{subtotal:.2f}", f"{tax:.2f}", f"{total:.2f}"

    c.setFont("Helvetica-Bold", 14)
    L.draw(c, 50, PAGE_H - 50, config["vendor"], font="Helvetica-Bold", size=14, tag="/vendor_name")
    c.setFont("Helvetica", 9)
    L.draw(
        c, 50, PAGE_H - 65, "Corporate Headquarters, Commercial District", font="Helvetica", size=9
    )
    L.draw(c, 50, PAGE_H - 77, "Financial Accounts Department", font="Helvetica", size=9)

    c.setFont("Helvetica-Bold", 16)
    L.draw_right(c, PAGE_W - 50, PAGE_H - 50, "INVOICE", font="Helvetica-Bold", size=16)
    c.setFont("Helvetica", 9)
    L.draw(c, 380, PAGE_H - 75, "Invoice #:", font="Helvetica", size=9)
    L.draw(
        c,
        460,
        PAGE_H - 75,
        config["invoice_number"],
        font="Helvetica",
        size=9,
        tag="/invoice_number",
    )
    L.draw(c, 380, PAGE_H - 89, "Invoice Date:", font="Helvetica", size=9)
    L.draw(
        c, 460, PAGE_H - 89, config["invoice_date"], font="Helvetica", size=9, tag="/invoice_date"
    )
    L.draw(c, 380, PAGE_H - 103, "Due Date:", font="Helvetica", size=9)
    L.draw(c, 460, PAGE_H - 103, config["due_date"], font="Helvetica", size=9, tag="/due_date")

    y_table = PAGE_H - 145
    c.setFont("Helvetica-Bold", 9)
    c.drawString(50, y_table, "Description")
    c.drawRightString(340, y_table, "Quantity")
    c.drawRightString(430, y_table, "Unit Price")
    c.drawRightString(540, y_table, "Amount")
    c.setLineWidth(0.5)
    c.line(50, y_table - 4, 540, y_table - 4)

    curr_y = y_table - 18
    line_items = []
    for idx, (desc, qty, unit_price, amt, cont) in enumerate(items):
        p = f"/line_items/{idx}"
        c.setFont("Helvetica", 9)
        L.draw(c, 50, curr_y, desc, font="Helvetica", size=9, tag=f"{p}/description")
        L.draw_right(c, 340, curr_y, qty, font="Helvetica", size=9, tag=f"{p}/quantity")
        L.draw_right(
            c, 430, curr_y, f"${unit_price}", font="Helvetica", size=9, tag=f"{p}/unit_price"
        )
        L.draw_right(c, 540, curr_y, f"${amt}", font="Helvetica", size=9, tag=f"{p}/amount")
        sub_y = curr_y
        for cont_line in cont:
            sub_y -= 11
            c.setFont("Helvetica", 8)
            L.draw(c, 60, sub_y, cont_line, font="Helvetica", size=8, tag=f"{p}/description")
        line_items.append(
            {
                "description": " ".join([desc, *cont]),
                "quantity": qty,
                "unit_price": unit_price,
                "amount": amt,
            }
        )
        curr_y = sub_y - 14

    c.setLineWidth(0.5)
    c.line(360, curr_y, 540, curr_y)
    curr_y -= 16
    c.setFont("Helvetica", 9)
    L.draw(c, 380, curr_y, "Subtotal:", font="Helvetica", size=9)
    L.draw_right(c, 540, curr_y, f"${sub_s}", font="Helvetica", size=9, tag="/subtotal")
    curr_y -= 14
    L.draw(c, 380, curr_y, f"{config['tax_name']}:", font="Helvetica", size=9)
    L.draw_right(c, 540, curr_y, f"${tax_s}", font="Helvetica", size=9, tag="/tax_total")
    curr_y -= 16
    c.setFont("Helvetica-Bold", 10)
    L.draw(c, 380, curr_y, "Total Due:", font="Helvetica-Bold", size=10)
    L.draw_right(c, 540, curr_y, f"${tot_s}", font="Helvetica-Bold", size=10, tag="/total")
    c.save()

    extraction = {
        "vendor_name": config["vendor"],
        "invoice_number": config["invoice_number"],
        "invoice_date": config["invoice_date"],
        "due_date": config["due_date"],
        "currency": config["currency"],
        "subtotal": sub_s,
        "tax_total": tax_s,
        "total": tot_s,
        "line_items": line_items,
    }
    return extraction, capture_truth(path, L)


def build_synthetic_invoice_case(pdf_path: Path, config: dict[str, Any] | None = None) -> EvalCase:
    cfg = config or DATASET_CONFIGS[0]
    extraction, links = make_invoice_pdf(pdf_path, cfg)
    case_id = str(cfg["case_id"])
    spec = SyntheticDocSpec(
        spec_id=f"spec_{case_id}",
        document_type=DocumentType.INVOICE,
        seed=42,
        n_rows=len(extraction["line_items"]),
        layout_variant=case_id,
        duplicate_amount_rate=0.2,
        wrap_rate=0.5,
    )
    return EvalCase(
        case_id=case_id,
        spec=spec,
        pdf_path=pdf_path.name,
        truth=GroundTruth(expected_extraction=extraction, links=links),
    )


def _generate(
    configs: list[dict[str, Any]],
    output_dir: str | Path,
    dataset_id: str,
    name: str,
    json_name: str,
    gold_name: str,
) -> EvalDataset:
    dest = Path(output_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    cases = [build_synthetic_invoice_case(dest / str(cfg["filename"]), cfg) for cfg in configs]
    dataset = EvalDataset(
        dataset_id=dataset_id,
        name=name,
        document_type=DocumentType.INVOICE,
        version="1.1",
        created_at=utcnow(),
        cases=cases,
    )
    for fname in (json_name, gold_name):
        (dest / fname).write_text(dataset.model_dump_json(indent=2), encoding="utf-8")
    print(f"Generated {len(cases)} invoice cases -> {dest / gold_name}")
    return dataset


def generate_invoice_dataset(output_dir: str | Path = "eval/datasets") -> EvalDataset:
    return _generate(
        DATASET_CONFIGS,
        output_dir,
        "ds_invoice_gold",
        "Invoice Gold Standard Alignment Benchmark",
        "synthetic_invoices.json",
        "invoice_gold.json",
    )


def generate_invoice_hard_dataset(output_dir: str | Path = "eval/datasets") -> EvalDataset:
    return _generate(
        HARD_CONFIGS,
        output_dir,
        "ds_invoice_hard",
        "Invoice Hard Split (twin rows, heavy wrap)",
        "invoice_hard.json",
        "invoice_hard.json",
    )


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "eval/datasets"
    generate_invoice_dataset(out)
    if "--hard" in sys.argv:
        generate_invoice_hard_dataset(out)
