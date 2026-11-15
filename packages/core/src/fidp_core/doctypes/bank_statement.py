# FILE: packages/core/src/fidp_core/doctypes/bank_statement.py
"""Bank-statement plugin: what to align, how to label fields, which checks apply."""

from fidp_contracts.alignment import (
    ArrayBinding,
    FieldBinding,
    GeometryRules,
    LayoutProfile,
    ScalarBinding,
)
from fidp_contracts.doctypes.bank_statement import BankStatementExtraction
from fidp_contracts.doctypes.base import DocumentType, EntityArray, ValidationRuleDescriptor
from fidp_contracts.results import DocumentInfo

SCHEMA_VERSION = "1.0"
PIPELINE_ID = "bank_statement.default"

# Mirrors the values hard-coded in geometry_index.Params until the geometry refactor lands.
BANK_STATEMENT_PROFILE = LayoutProfile(
    document_type=DocumentType.BANK_STATEMENT,
    geometry=GeometryRules(seg_gap_factor=1.6, col_cluster_gap=15.0),
    arrays=[
        ArrayBinding(
            pointer="/transactions",
            table_kind="transactions",
            row_kinds=["txn"],
            fields={
                "date": FieldBinding(role="date", type="date"),
                "description": FieldBinding(role="desc", type="text"),
                "withdrawal": FieldBinding(role="withdrawn", type="amount"),
                "deposit": FieldBinding(role="deposited", type="amount"),
                "balance": FieldBinding(role="balance", type="amount"),
            },
        )
    ],
    scalars=[
        ScalarBinding(pointer="/institution", type="text"),
        ScalarBinding(pointer="/account_holder", type="text"),
        ScalarBinding(
            pointer="/account_number_masked",
            type="id",
            label_patterns=[r"account\s*(?:number|no|num|#)"],
        ),
        ScalarBinding(pointer="/account_type", type="text"),
        ScalarBinding(pointer="/currency", type="text", derived=True),
        ScalarBinding(pointer="/period_start", type="date"),
        ScalarBinding(pointer="/period_end", type="date"),
        ScalarBinding(
            pointer="/opening_balance", type="amount", label_patterns=[r"opening balance"]
        ),
        ScalarBinding(
            pointer="/closing_balance", type="amount", label_patterns=[r"closing balance"]
        ),
        ScalarBinding(
            pointer="/total_withdrawals", type="amount", label_patterns=[r"total withdrawals"]
        ),
        ScalarBinding(pointer="/total_deposits", type="amount", label_patterns=[r"total deposits"]),
    ],
)

ENTITY_ARRAYS = [
    EntityArray(
        pointer="/transactions",
        item_label="Transaction",
        key_fields=["date", "withdrawal", "deposit", "balance"],
    )
]

FIELD_LABELS = {
    "/institution": "Institution",
    "/account_holder": "Account holder",
    "/account_number_masked": "Account number",
    "/account_type": "Account type",
    "/currency": "Currency",
    "/period_start": "Period start",
    "/period_end": "Period end",
    "/opening_balance": "Opening balance",
    "/closing_balance": "Closing balance",
    "/total_withdrawals": "Total withdrawals",
    "/total_deposits": "Total deposits",
    "/transactions/*/date": "Date",
    "/transactions/*/description": "Description",
    "/transactions/*/withdrawal": "Withdrawal",
    "/transactions/*/deposit": "Deposit",
    "/transactions/*/balance": "Balance",
}

VALIDATION_RULES = [
    ValidationRuleDescriptor(
        id="transaction_dates",
        title="Transaction dates",
        description="Every transaction falls inside the statement period.",
        default_severity="warning",
    ),
    ValidationRuleDescriptor(
        id="transaction_amounts",
        title="Transaction amounts",
        description="Each transaction is exactly one positive withdrawal or deposit.",
        default_severity="warning",
    ),
    ValidationRuleDescriptor(
        id="balance_chain",
        title="Running balance",
        description="Each balance equals the previous balance minus withdrawals plus deposits.",
    ),
    ValidationRuleDescriptor(
        id="summary_totals",
        title="Summary totals",
        description="Opening balance, totals and closing balance reconcile with the transactions.",
    ),
]


def build_document_info(x: BankStatementExtraction, page_count: int | None = None) -> DocumentInfo:
    """Derive DocumentInfo from the extraction so the two never disagree."""
    ids = {"account_number": x.account_number_masked} if x.account_number_masked else {}
    return DocumentInfo(
        page_count=page_count,
        issuer=x.institution,
        currency=x.currency,
        document_date=x.period_end,
        identifiers=ids,
    )
