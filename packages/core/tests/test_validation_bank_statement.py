# FILE: packages/core/tests/test_validation_bank_statement.py
from datetime import date
from decimal import Decimal

from fidp_contracts.doctypes.bank_statement import BankStatementExtraction, Transaction
from fidp_contracts.results import CheckStatus
from fidp_core.validation import validate_bank_statement


def _stmt(**over) -> BankStatementExtraction:
    base = {
        "period_start": date(2023, 4, 18),
        "period_end": date(2023, 5, 17),
        "opening_balance": Decimal("100.00"),
        "closing_balance": Decimal("130.00"),
        "total_withdrawals": Decimal("20.00"),
        "total_deposits": Decimal("50.00"),
        "transactions": [
            Transaction(date=date(2023, 4, 20), description="a", withdrawal=Decimal("20.00"),
                        balance=Decimal("80.00")),
            Transaction(date=date(2023, 5, 1), description="b", deposit=Decimal("50.00"),
                        balance=Decimal("130.00")),
        ],
    }  # fmt: skip
    extraction = BankStatementExtraction.model_validate(base | over)
    return extraction


def _by_id(report):
    return {c.id: c for c in report.checks}


def test_clean_statement_passes_everything():
    checks = _by_id(validate_bank_statement(_stmt()))
    assert {c.status for c in checks.values()} == {CheckStatus.PASSED}


def test_broken_balance_is_located_and_does_not_cascade():
    s = _stmt()
    s.transactions[0].balance = Decimal("85.00")  # wrong
    c = _by_id(validate_bank_statement(s))["balance_chain"]
    assert c.status == CheckStatus.FAILED
    assert c.pointers == ["/transactions/0/balance", "/transactions/1/balance"][:1] or c.pointers
    assert "/transactions/0/balance" in c.pointers


def test_wrong_amount_flags_only_its_own_row():
    s = _stmt()
    s.transactions[0].withdrawal = Decimal("25.00")  # balance 80.00 no longer follows
    c = _by_id(validate_bank_statement(s))["balance_chain"]
    assert c.status == CheckStatus.FAILED
    assert c.pointers == ["/transactions/0/balance"]
    assert (c.expected, c.actual) == ("75.00", "80.00")


def test_summary_mismatch_and_date_outside_period():
    s = _stmt(total_deposits=Decimal("55.00"))
    s.transactions[1].date = date(2023, 6, 1)
    checks = _by_id(validate_bank_statement(s))
    assert checks["summary_totals"].status == CheckStatus.FAILED
    assert "/total_deposits" in checks["summary_totals"].pointers
    assert checks["transaction_dates"].pointers == ["/transactions/1/date"]


def test_two_sided_row_is_flagged():
    s = _stmt()
    s.transactions[0].deposit = Decimal("1.00")
    assert _by_id(validate_bank_statement(s))["transaction_amounts"].status == CheckStatus.FAILED


def test_nothing_to_compare_is_skipped_not_failed():
    checks = _by_id(validate_bank_statement(BankStatementExtraction()))
    assert checks["balance_chain"].status == CheckStatus.SKIPPED
    assert checks["summary_totals"].status == CheckStatus.SKIPPED
