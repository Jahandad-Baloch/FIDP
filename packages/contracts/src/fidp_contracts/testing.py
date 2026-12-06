# FILE: packages/contracts/src/fidp_contracts/testing.py
"""Small factories shared by the test suites of every package (contracts, core, api, eval)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from fidp_contracts.doctypes.registry import AnyResult

from .common import new_node_id
from .doctypes.bank_statement import BankStatementExtraction, Transaction
from .documents import DocumentRecord
from .provenance import Link, LinkStatus, ProvenanceMap, Span
from .results import DocumentInfo, FieldMeta
from .settings import LlmProvider, LlmSelection

NOW = datetime(2026, 10, 15, tzinfo=UTC)


def make_llm_selection(**over: Any) -> LlmSelection:
    """A valid `LlmSelection`; override any field."""
    base = {"provider": LlmProvider.OPENAI, "model": "test-model"}
    return LlmSelection(**(base | over))


def make_document_record(**over: Any) -> DocumentRecord:
    """A minimal queued-document record; override any field."""
    base: dict[str, object] = {
        "document_id": "d1",
        "user_id": "u1",
        "filename": "a.pdf",
        "size_bytes": 1,
        "sha256": "x" * 64,
        "uploaded_at": NOW,
        "updated_at": NOW,
    }
    return DocumentRecord.model_validate(base | over)


def make_result(**over: Any) -> tuple[AnyResult, str, str]:
    """A one-transaction bank-statement result; returns (result, node_id_1, node_id_2).

    n1 is the linked, low-confidence withdrawal; n2 is the unlinked, high-confidence balance.
    """
    from .doctypes.bank_statement import BankStatementResult

    n1, n2 = new_node_id(), new_node_id()
    span = Span(page=1, word_ids=["p1w1"], rects=[(10, 10, 50, 20)])
    base: dict[str, object] = {
        "result_id": "r1",
        "document_id": "d1",
        "run_id": "run1",
        "version": 1,
        "schema_version": "1.0",
        "created_at": NOW,
        "created_by": "system",
        "document_info": DocumentInfo(page_count=2, currency="CAD"),
        "extraction": BankStatementExtraction(
            transactions=[
                Transaction(
                    date=date(2023, 4, 24),
                    description="MB-Transfer",
                    withdrawal=Decimal("344.22"),
                    balance=Decimal("2276.12"),
                )
            ]
        ),
        "node_ids": {"/transactions/0/withdrawal": n1, "/transactions/0/balance": n2},
        "field_meta": {
            "/transactions/0/withdrawal": FieldMeta(node_id=n1, confidence=0.6),
            "/transactions/0/balance": FieldMeta(node_id=n2, confidence=0.99),
        },
        "provenance": ProvenanceMap(
            links={
                "/transactions/0/withdrawal": Link(
                    node_id=n1, status=LinkStatus.EXACT, confidence=0.98, spans=[span]
                ),
                "/transactions/0/balance": Link(node_id=n2, status=LinkStatus.UNLINKED),
            }
        ),
    }
    result = BankStatementResult.model_validate(base | over)
    return result, n1, n2
