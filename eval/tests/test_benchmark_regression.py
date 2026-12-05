# eval/tests/test_benchmark_regression.py
"""Automated CI Quality Gate: Alignment & Extraction Regression Test."""

from pathlib import Path

import pytest
from fidp_contracts.alignment import AlignerConfig
from fidp_contracts.doctypes.bank_statement import BankStatementExtraction
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.doctypes.invoice import InvoiceExtraction
from fidp_contracts.evaluation import EvalDataset
from fidp_core.validation import validate_bank_statement, validate_invoice
from fidp_eval.gates import evaluate_gates, gates_passed, policy_for
from fidp_eval.runner import run_benchmark
from fidp_eval.synthetic.invoice import generate_invoice_dataset
from fidp_eval.synthetic.statement import generate_statement_dataset

DATASETS_DIR = Path("eval/datasets")
GOLD_VERSION = "1.1"


@pytest.fixture(scope="module", autouse=True)
def ensure_gold_datasets():
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    for fname, gen in (
        ("bank_statement_gold.json", generate_statement_dataset),
        ("invoice_gold.json", generate_invoice_dataset),
    ):
        p = DATASETS_DIR / fname
        stale = True
        if p.exists():
            stale = EvalDataset.model_validate_json(p.read_text()).version != GOLD_VERSION
        if stale:
            gen(DATASETS_DIR)


def test_bank_statement_gold_regression_gate():
    """CI Gate: Bank statement alignment precision >= 95% and coverage >= 90%."""
    dataset = EvalDataset.model_validate_json(
        (DATASETS_DIR / "bank_statement_gold.json").read_text()
    )
    run = run_benchmark(dataset, DATASETS_DIR, cfg=AlignerConfig(), iou_threshold=0.5)
    results = evaluate_gates(run.aggregate, policy_for(DocumentType.BANK_STATEMENT))
    assert gates_passed(results), results
    assert all(not c.failures for c in run.cases), "exhaustive truth ⇒ zero failures expected"

    # Verify arithmetic validation checks on ground-truth extraction
    for c in dataset.cases:
        stmt = BankStatementExtraction.model_validate(c.truth.expected_extraction)
        report = validate_bank_statement(stmt)
        assert report.passed, f"Arithmetic validation failed on bank statement case: {c.case_id}"


def test_invoice_gold_regression_gate():
    """CI Gate: Invoice alignment precision >= 90%, recall >= 85%, and row match >= 90%."""
    dataset = EvalDataset.model_validate_json((DATASETS_DIR / "invoice_gold.json").read_text())
    run = run_benchmark(dataset, DATASETS_DIR, cfg=AlignerConfig(), iou_threshold=0.5)
    results = evaluate_gates(run.aggregate, policy_for(DocumentType.INVOICE))
    assert gates_passed(results), results
    assert all(f.kind != "spurious_link" for c in run.cases for f in c.failures)

    # Verify arithmetic validation checks on ground-truth extraction
    for c in dataset.cases:
        inv = InvoiceExtraction.model_validate(c.truth.expected_extraction)
        report = validate_invoice(inv)
        assert report.passed, f"Arithmetic validation failed on invoice case: {c.case_id}"
