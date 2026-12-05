# File: eval/src/fidp_eval/gates.py
"""Single source of truth for benchmark quality gates (report, CLI exit code, tests)."""

from __future__ import annotations

from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.evaluation import EvalMetrics
from pydantic import BaseModel


class GatePolicy(BaseModel):
    link_precision: float = 0.90
    link_recall: float = 0.85
    coverage: float = 0.90
    mean_iou: float = 0.70
    row_match_rate: float | None = 0.90
    extraction_accuracy: float | None = None  # only enforced for extractor runs


class GateResult(BaseModel):
    name: str
    actual: float | None
    threshold: float
    passed: bool


# Ratchet plan (docs/eval): after the ledger-truth fix is verified green in CI,
# raise invoice to P>=0.95 / R>=0.95 / coverage>=0.95 and statement IoU>=0.90.
STATEMENT_GATES = GatePolicy(
    link_precision=0.95, link_recall=0.95, coverage=0.95, mean_iou=0.85, row_match_rate=0.95
)
INVOICE_GATES = GatePolicy(
    link_precision=0.90, link_recall=0.85, coverage=0.85, mean_iou=0.70, row_match_rate=0.90
)
GENERIC_GATES = GatePolicy()


def policy_for(doc_type: DocumentType | None) -> GatePolicy:
    if doc_type == DocumentType.BANK_STATEMENT:
        return STATEMENT_GATES
    if doc_type == DocumentType.INVOICE:
        return INVOICE_GATES
    return GENERIC_GATES


def evaluate_gates(m: EvalMetrics, policy: GatePolicy) -> list[GateResult]:
    checks: list[tuple[str, float | None, float | None]] = [
        ("link_precision", m.link_precision, policy.link_precision),
        ("link_recall", m.link_recall, policy.link_recall),
        ("coverage", m.coverage, policy.coverage),
        ("mean_iou", m.mean_iou, policy.mean_iou),
        ("row_match_rate", m.row_match_rate, policy.row_match_rate),
        ("extraction_accuracy", m.extraction_accuracy, policy.extraction_accuracy),
    ]
    out: list[GateResult] = []
    for name, actual, threshold in checks:
        if threshold is None:
            continue
        out.append(
            GateResult(
                name=name,
                actual=actual,
                threshold=threshold,
                passed=actual is not None and actual >= threshold,
            )
        )
    return out


def gates_passed(results: list[GateResult]) -> bool:
    return all(r.passed for r in results)
