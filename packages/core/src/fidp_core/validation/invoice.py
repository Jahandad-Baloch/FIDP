"""Invoice checks. Ids match `VALIDATION_RULES` in `fidp_core.doctypes.invoice`."""

from decimal import ROUND_HALF_UP, Decimal

from fidp_contracts.doctypes.invoice import InvoiceExtraction
from fidp_contracts.results import CheckStatus, Severity, ValidationCheck, ValidationReport

ZERO = Decimal(0)
CENT = Decimal("0.01")
MAX_POINTERS = 20


def _fmt(v: Decimal) -> str:
    return f"{v:.2f}"


def _check(
    check_id: str,
    status: CheckStatus,
    message: str,
    *,
    severity: Severity = Severity.ERROR,
    pointers: list[str] | None = None,
    expected: str | None = None,
    actual: str | None = None,
) -> ValidationCheck:
    return ValidationCheck(
        id=check_id,
        severity=severity,
        status=status,
        message=message,
        pointers=(pointers or [])[:MAX_POINTERS],
        expected=expected,
        actual=actual,
    )


def invoice_totals(x: InvoiceExtraction) -> ValidationCheck:
    """Line items sum to subtotal; subtotal plus tax equals the grand total."""
    cid = "invoice_totals"
    problems: list[str] = []
    pointers: list[str] = []
    compared = 0
    first_expected: str | None = None
    first_actual: str | None = None

    def record_mismatch(msg: str, ptrs: list[str], expected: Decimal, actual: Decimal) -> None:
        nonlocal first_expected, first_actual
        problems.append(msg)
        pointers.extend(ptrs)
        if first_expected is None:
            first_expected = _fmt(expected)
            first_actual = _fmt(actual)

    # 1. Line items sum vs Subtotal
    items_with_amount = [it for it in x.line_items if it.amount is not None]
    if items_with_amount:
        items_sum = sum((it.amount for it in items_with_amount), ZERO)
        if x.subtotal is not None:
            compared += 1
            if items_sum != x.subtotal:
                record_mismatch(
                    f"Line items sum ({_fmt(items_sum)}) does not match subtotal ({_fmt(x.subtotal)})",
                    ["/subtotal"]
                    + [
                        f"/line_items/{i}/amount"
                        for i, it in enumerate(x.line_items)
                        if it.amount is not None
                    ],
                    items_sum,
                    x.subtotal,
                )

    # 2. Subtotal + Tax vs Total
    if x.subtotal is not None and x.total is not None:
        compared += 1
        if x.tax_total is not None:
            expected_total = x.subtotal + x.tax_total
            if expected_total != x.total:
                record_mismatch(
                    f"Subtotal ({_fmt(x.subtotal)}) + tax ({_fmt(x.tax_total)}) = {_fmt(expected_total)}, "
                    f"does not match total ({_fmt(x.total)})",
                    ["/subtotal", "/tax_total", "/total"],
                    expected_total,
                    x.total,
                )
        else:
            # When tax is omitted, subtotal must equal grand total
            if x.subtotal != x.total:
                record_mismatch(
                    f"Subtotal ({_fmt(x.subtotal)}) does not equal total ({_fmt(x.total)}) and tax is missing",
                    ["/subtotal", "/total"],
                    x.subtotal,
                    x.total,
                )
    elif x.subtotal is None and items_with_amount and x.total is not None:
        # Fallback: if subtotal is missing, reconcile line items sum directly against total
        compared += 1
        items_sum = sum((it.amount for it in items_with_amount), ZERO)
        tax = x.tax_total or ZERO
        expected_total = items_sum + tax
        if expected_total != x.total:
            record_mismatch(
                f"Line items sum ({_fmt(items_sum)}) + tax ({_fmt(tax)}) = {_fmt(expected_total)}, "
                f"does not match total ({_fmt(x.total)})",
                ["/total"] + (["/tax_total"] if x.tax_total is not None else []),
                expected_total,
                x.total,
            )

    if not compared:
        return _check(cid, CheckStatus.SKIPPED, "Not enough values to reconcile invoice totals.")
    if not problems:
        return _check(cid, CheckStatus.PASSED, "Invoice totals reconcile.")

    return _check(
        cid,
        CheckStatus.FAILED,
        "; ".join(problems),
        pointers=sorted(set(pointers)),
        expected=first_expected,
        actual=first_actual,
    )


def line_item_math(x: InvoiceExtraction) -> ValidationCheck:
    """Each line item amount equals quantity multiplied by unit price (with penny rounding)."""
    cid = "line_item_math"
    bad_indices: list[int] = []
    compared = 0

    for i, it in enumerate(x.line_items):
        if it.quantity is not None and it.unit_price is not None and it.amount is not None:
            compared += 1
            expected = (it.quantity * it.unit_price).quantize(CENT, rounding=ROUND_HALF_UP)
            # Allow up to 1-cent rounding difference due to per-unit float/sub-cent precision
            if abs(expected - it.amount) > CENT:
                bad_indices.append(i)

    if not compared:
        return _check(
            cid,
            CheckStatus.SKIPPED,
            "No line items with quantity, unit price, and amount to compare.",
            severity=Severity.WARNING,
        )
    if bad_indices:
        ptrs: list[str] = []
        for i in bad_indices:
            ptrs.extend(
                [
                    f"/line_items/{i}/quantity",
                    f"/line_items/{i}/unit_price",
                    f"/line_items/{i}/amount",
                ]
            )
        return _check(
            cid,
            CheckStatus.FAILED,
            f"{len(bad_indices)} line items do not equal quantity * unit price.",
            severity=Severity.WARNING,
            pointers=ptrs,
        )

    return _check(
        cid,
        CheckStatus.PASSED,
        f"All {compared} line item amounts agree with quantity * unit price.",
        severity=Severity.WARNING,
    )


def invoice_dates(x: InvoiceExtraction) -> ValidationCheck:
    """Due date is on or after the invoice date."""
    cid = "invoice_dates"
    if x.invoice_date is None or x.due_date is None:
        return _check(
            cid,
            CheckStatus.SKIPPED,
            "Invoice date or due date missing.",
            severity=Severity.WARNING,
        )

    if x.due_date < x.invoice_date:
        return _check(
            cid,
            CheckStatus.FAILED,
            f"Due date ({x.due_date.isoformat()}) is before invoice date ({x.invoice_date.isoformat()}).",
            severity=Severity.WARNING,
            pointers=["/invoice_date", "/due_date"],
            expected=x.invoice_date.isoformat(),
            actual=x.due_date.isoformat(),
        )

    return _check(
        cid,
        CheckStatus.PASSED,
        "Due date is on or after invoice date.",
        severity=Severity.WARNING,
    )


def validate_invoice(x: InvoiceExtraction) -> ValidationReport:
    """Run all invoice validation checks."""
    checks = [
        invoice_totals(x),
        line_item_math(x),
        invoice_dates(x),
    ]
    return ValidationReport(checks=checks)
