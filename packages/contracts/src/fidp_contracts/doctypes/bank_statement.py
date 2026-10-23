# FILE: packages/contracts/src/fidp_contracts/doctypes/bank_statement.py
"""Bank statement payload contract and typed envelope."""

from datetime import date
from decimal import Decimal
from typing import Literal

from ..common import Contract, CurrencyCode
from ..results import ExtractionResult
from .base import DocumentType


class Transaction(Contract):
    date: date
    description: str
    withdrawal: Decimal | None = None
    deposit: Decimal | None = None
    balance: Decimal | None = None


class BankStatementExtraction(Contract):
    institution: str | None = None
    account_holder: str | None = None
    account_number_masked: str | None = None
    account_type: str | None = None
    currency: CurrencyCode | None = None
    period_start: date | None = None
    period_end: date | None = None
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    total_withdrawals: Decimal | None = None
    total_deposits: Decimal | None = None
    transactions: list[Transaction] = []


class BankStatementResult(
    ExtractionResult[BankStatementExtraction, Literal[DocumentType.BANK_STATEMENT]]
):
    document_type: Literal[DocumentType.BANK_STATEMENT] = DocumentType.BANK_STATEMENT
