"""Bank-statement checks. Ids match `VALIDATION_RULES` in `fidp_core.doctypes.bank_statement`."""

from decimal import Decimal

from fidp_contracts.doctypes.bank_statement import BankStatementExtraction
from fidp_contracts.results import CheckStatus, Severity, ValidationCheck, ValidationReport

ZERO = Decimal(0)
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


def balance_chain(x: BankStatementExtraction) -> ValidationCheck:
    """Each printed balance = previous balance - withdrawal + deposit (anchored at the opening)."""
    prev = x.opening_balance
    compared = 0
    failures: list[tuple[int, Decimal, Decimal]] = []
    for i, t in enumerate(x.transactions):
        delta = (t.deposit or ZERO) - (t.withdrawal or ZERO)
        if prev is None:  # no anchor yet: start at the first printed balance
            prev = t.balance
            continue
        expected = prev + delta
        if t.balance is None:
            prev = expected
            continue
        compared += 1
        if expected != t.balance:
            failures.append((i, expected, t.balance))
        prev = t.balance  # resync to the printed value: an amount error flags only its own row
    if not compared:
        return _check("balance_chain", CheckStatus.SKIPPED, "No printed balances to compare.")
    if not failures:
        return _check("balance_chain", CheckStatus.PASSED, f"{compared} running balances agree.")
    first = failures[0]
    return _check(
        "balance_chain",
        CheckStatus.FAILED,
        f"{len(failures)} of {compared} running balances do not follow from the previous one.",
        pointers=[f"/transactions/{i}/balance" for i, *_ in failures],
        expected=_fmt(first[1]),
        actual=_fmt(first[2]),
    )


def summary_totals(x: BankStatementExtraction) -> ValidationCheck:
    """Summary block reconciles with the transactions and with itself."""
    problems: list[str] = []
    pointers: list[str] = []
    compared = 0
    w_sum = sum((t.withdrawal or ZERO for t in x.transactions), ZERO)
    d_sum = sum((t.deposit or ZERO for t in x.transactions), ZERO)

    def compare(label: str, pointer: str, expected: Decimal, actual: Decimal | None) -> None:
        nonlocal compared
        if actual is None:
            return
        compared += 1
        if expected != actual:
            problems.append(f"{label}: expected {_fmt(expected)}, found {_fmt(actual)}")
            pointers.append(pointer)

    if x.transactions:
        compare("Total withdrawals", "/total_withdrawals", w_sum, x.total_withdrawals)
        compare("Total deposits", "/total_deposits", d_sum, x.total_deposits)
        last = next((t.balance for t in reversed(x.transactions) if t.balance is not None), None)
        if last is not None and x.closing_balance is not None:
            compare("Closing balance vs last balance", "/closing_balance", last, x.closing_balance)
    if (
        x.opening_balance is not None
        and x.total_withdrawals is not None
        and x.total_deposits is not None
    ):
        implied = x.opening_balance - x.total_withdrawals + x.total_deposits
        compare("Opening - withdrawals + deposits", "/closing_balance", implied, x.closing_balance)

    if not compared:
        return _check("summary_totals", CheckStatus.SKIPPED, "Not enough values to reconcile.")
    if not problems:
        return _check("summary_totals", CheckStatus.PASSED, "Summary totals reconcile.")
    return _check(
        "summary_totals", CheckStatus.FAILED, "; ".join(problems), pointers=sorted(set(pointers))
    )


def transaction_dates(x: BankStatementExtraction) -> ValidationCheck:
    """Period is ordered and every transaction falls inside it."""
    cid = "transaction_dates"
    if x.period_start is None or x.period_end is None:
        return _check(cid, CheckStatus.SKIPPED, "No statement period.", severity=Severity.WARNING)
    if x.period_start > x.period_end:
        return _check(
            cid,
            CheckStatus.FAILED,
            "Period start is after period end.",
            severity=Severity.WARNING,
            pointers=["/period_start", "/period_end"],
        )
    outside = [
        i for i, t in enumerate(x.transactions) if not x.period_start <= t.date <= x.period_end
    ]
    if outside:
        return _check(
            cid,
            CheckStatus.FAILED,
            f"{len(outside)} transactions fall outside the statement period.",
            severity=Severity.WARNING,
            pointers=[f"/transactions/{i}/date" for i in outside],
        )
    return _check(
        cid, CheckStatus.PASSED, "All dates are inside the period.", severity=Severity.WARNING
    )


def transaction_amounts(x: BankStatementExtraction) -> ValidationCheck:
    """Each row has exactly one amount column filled, and it is positive."""
    cid = "transaction_amounts"
    bad: list[int] = []
    for i, t in enumerate(x.transactions):
        one_sided = (t.withdrawal is None) != (t.deposit is None)
        amount = t.withdrawal if t.withdrawal is not None else t.deposit
        if not one_sided or (amount is not None and amount <= 0):
            bad.append(i)
    if bad:
        return _check(
            cid,
            CheckStatus.FAILED,
            f"{len(bad)} transactions are not exactly one positive withdrawal or deposit.",
            severity=Severity.WARNING,
            pointers=[f"/transactions/{i}" for i in bad],
        )
    return _check(cid, CheckStatus.PASSED, "Amounts look sane.", severity=Severity.WARNING)


def validate_bank_statement(x: BankStatementExtraction) -> ValidationReport:
    """Run all bank-statement checks."""
    checks = [balance_chain(x), summary_totals(x), transaction_dates(x), transaction_amounts(x)]
    return ValidationReport(checks=checks)
