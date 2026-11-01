# packages/core/src/fidp_core/doctypes/_template/validation.py
"""Template: Deterministic validation checks and arithmetic reconciliation."""

from decimal import ROUND_HALF_UP, Decimal

from fidp_contracts.results import CheckStatus, Severity, ValidationCheck, ValidationReport

from .schema import CustomExtraction

ZERO = Decimal(0)
CENT = Decimal("0.01")


def validate_item_math(x: CustomExtraction) -> ValidationCheck:
    """Validate quantity * unit_price == amount with penny rounding tolerance."""
    cid = "item_math"
    mismatches = []
    pointers = []

    for idx, item in enumerate(x.items):
        if item.quantity is not None and item.unit_price is not None and item.amount is not None:
            expected = (item.quantity * item.unit_price).quantize(CENT, rounding=ROUND_HALF_UP)
            if abs(expected - item.amount) > CENT:
                mismatches.append(idx)
                pointers.extend([f"/items/{idx}/quantity", f"/items/{idx}/amount"])

    if not x.items:
        return ValidationCheck(
            id=cid,
            status=CheckStatus.SKIPPED,
            severity=Severity.WARNING,
            message="No line items present to validate.",
        )

    if mismatches:
        return ValidationCheck(
            id=cid,
            status=CheckStatus.FAILED,
            severity=Severity.WARNING,
            message=f"{len(mismatches)} item(s) amount != quantity * unit price.",
            pointers=pointers,
        )

    return ValidationCheck(
        id=cid,
        status=CheckStatus.PASSED,
        severity=Severity.WARNING,
        message="All item calculations agree.",
    )


def validate_totals(x: CustomExtraction) -> ValidationCheck:
    """Validate that items sum to subtotal, and subtotal + tax equals grand total."""
    cid = "totals_reconciliation"
    amounts = [it.amount for it in x.items if it.amount is not None]

    if not amounts and x.total_amount is None:
        return ValidationCheck(
            id=cid,
            status=CheckStatus.SKIPPED,
            severity=Severity.ERROR,
            message="No totals available to reconcile.",
        )

    items_sum = sum(amounts, ZERO)
    tax = x.tax_total or ZERO
    expected_total = (x.subtotal or items_sum) + tax

    if x.total_amount is not None and abs(expected_total - x.total_amount) > CENT:
        return ValidationCheck(
            id=cid,
            status=CheckStatus.FAILED,
            severity=Severity.ERROR,
            message=f"Calculated total ({expected_total}) differs from total_amount ({x.total_amount}).",
            pointers=["/subtotal", "/tax_total", "/total_amount"],
            expected=f"{expected_total:.2f}",
            actual=f"{x.total_amount:.2f}",
        )

    return ValidationCheck(
        id=cid,
        status=CheckStatus.PASSED,
        severity=Severity.ERROR,
        message="Document totals reconcile.",
    )


def validate_custom(x: CustomExtraction) -> ValidationReport:
    """Run all validation rules for this document type."""
    return ValidationReport(
        checks=[
            validate_totals(x),
            validate_item_math(x),
        ]
    )
