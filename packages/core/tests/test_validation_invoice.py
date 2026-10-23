from datetime import date
from decimal import Decimal

from fidp_contracts.doctypes.invoice import InvoiceExtraction, InvoiceLineItem
from fidp_contracts.results import CheckStatus
from fidp_core.validation.invoice import validate_invoice


def test_clean_invoice_reconciles():
    doc = InvoiceExtraction(
        vendor_name="Acme Corp",
        invoice_number="INV-2026-001",
        invoice_date=date(2026, 3, 1),
        due_date=date(2026, 3, 31),
        subtotal=Decimal("150.00"),
        tax_total=Decimal("19.50"),
        total=Decimal("169.50"),
        line_items=[
            InvoiceLineItem(
                description="Consulting",
                quantity=Decimal("10"),
                unit_price=Decimal("10.00"),
                amount=Decimal("100.00"),
            ),
            InvoiceLineItem(
                description="Travel",
                quantity=Decimal("1"),
                unit_price=Decimal("50.00"),
                amount=Decimal("50.00"),
            ),
        ],
    )
    report = validate_invoice(doc)
    assert report.passed
    assert all(c.status == CheckStatus.PASSED for c in report.checks)


def test_invoice_totals_mismatch():
    doc = InvoiceExtraction(
        subtotal=Decimal("100.00"),
        tax_total=Decimal("15.00"),
        total=Decimal("120.00"),  # Expected 115.00
        line_items=[
            InvoiceLineItem(description="Item A", amount=Decimal("90.00")),  # Expected 100.00
        ],
    )
    report = validate_invoice(doc)
    totals_check = next(c for c in report.checks if c.id == "invoice_totals")
    assert totals_check.status == CheckStatus.FAILED
    assert "/subtotal" in totals_check.pointers
    assert "/total" in totals_check.pointers


def test_invoice_dates_chronology():
    doc = InvoiceExtraction(
        invoice_date=date(2026, 4, 15),
        due_date=date(2026, 4, 1),  # Invalid: due date before invoice date
    )
    report = validate_invoice(doc)
    dates_check = next(c for c in report.checks if c.id == "invoice_dates")
    assert dates_check.status == CheckStatus.FAILED
    assert "/due_date" in dates_check.pointers
