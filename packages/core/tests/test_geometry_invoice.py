# packages/core/tests/test_geometry_invoice.py
"""Test geometry indexing and layout adaptation for invoices."""

from decimal import Decimal
from pathlib import Path

import pytest
from fidp_core.geometry.geometry_index import GeometryIndex
from fidp_core.geometry.layout_adapter import layout_from_geometry_dict
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def create_synthetic_invoice_pdf(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    h = letter[1]

    # Header / Vendor info
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, h - 50, "Acme Solutions Ltd")
    c.setFont("Helvetica", 10)
    c.drawString(50, h - 68, "123 Innovation Way, Tech City")
    c.drawString(50, h - 82, "Tax ID: GB123456789")

    c.drawRightString(550, h - 50, "INVOICE")
    c.drawString(420, h - 68, "Invoice Number: INV-2026-0042")
    c.drawString(420, h - 82, "Invoice Date: 2026-03-15")
    c.drawString(420, h - 96, "Due Date: 2026-04-15")

    # Table Header
    y = h - 140
    c.setFont("Helvetica-Bold", 9)
    c.drawString(50, y, "Description")
    c.drawRightString(360, y, "Quantity")
    c.drawRightString(440, y, "Unit Price")
    c.drawRightString(540, y, "Amount")

    # Line items
    c.setFont("Helvetica", 9)
    items = [
        (
            "Cloud Hosting Professional Tier",
            2,
            "150.00",
            "300.00",
            ["Includes 24/7 dedicated monitoring"],
        ),
        ("Database Storage Add-on (100GB)", 1, "45.00", "45.00", []),
        (
            "Consulting Engineering Services",
            10,
            "95.00",
            "950.00",
            ["Architecture review & migration planning"],
        ),
    ]

    for desc, qty, price, amt, cont in items:
        y -= 20
        c.drawString(50, y, desc)
        c.drawRightString(360, y, str(qty))
        c.drawRightString(440, y, f"${price}")
        c.drawRightString(540, y, f"${amt}")
        for line in cont:
            y -= 12
            c.drawString(60, y, line)

    # Summary
    y -= 40
    c.drawString(380, y, "Subtotal:")
    c.drawRightString(540, y, "$1,295.00")
    y -= 16
    c.drawString(380, y, "Tax (15%):")
    c.drawRightString(540, y, "$194.25")
    y -= 18
    c.setFont("Helvetica-Bold", 10)
    c.drawString(380, y, "Total Due:")
    c.drawRightString(540, y, "$1,489.25")

    c.save()


@pytest.fixture
def invoice_index(tmp_path: Path) -> GeometryIndex:
    pdf_path = tmp_path / "test_invoice.pdf"
    create_synthetic_invoice_pdf(pdf_path)
    return GeometryIndex.build(str(pdf_path))


# packages/core/tests/test_geometry_invoice.py (Lines 91-103)


def test_invoice_table_and_rows_detected(invoice_index: GeometryIndex) -> None:
    assert invoice_index.table_kind == "line_items"
    assert len(invoice_index.rows) == 3
    assert all(r.kind == "line_item" for r in invoice_index.rows)

    first_row = invoice_index.rows[0]
    assert "desc" in first_row.cells
    assert "amount" in first_row.cells
    assert "Cloud Hosting" in first_row.cells["desc"].text
    assert "Includes 24/7" in first_row.cells["desc"].text
    amt_val = first_row.values.get("amount")
    assert amt_val is not None
    assert Decimal(amt_val) == Decimal("300.00")


def test_invoice_summary_key_values(invoice_index: GeometryIndex) -> None:
    assert len(invoice_index.label_values) >= 2
    norms = [kv["label_norm"] for kv in invoice_index.label_values]
    assert any("subtotal" in n for n in norms)
    assert any("total" in n for n in norms)


def test_invoice_layout_adapter_conversion(invoice_index: GeometryIndex) -> None:
    layout = layout_from_geometry_dict(invoice_index.to_dict())
    assert len(layout.tables) == 1
    t = layout.tables[0]
    assert t.kind == "line_items"
    assert len(t.rows) == 3
    assert t.rows[0].kind == "line_item"
    roles = {c.role for c in t.columns}
    assert {"desc", "amount"}.issubset(roles)
