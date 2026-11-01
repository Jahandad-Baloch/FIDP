# eval/tests/test_benchmark_regression.py
"""Automated CI Quality Gate: Alignment & Extraction Regression Test."""

from pathlib import Path

import pytest
from fidp_contracts.alignment import AlignerConfig
from fidp_contracts.doctypes.bank_statement import BankStatementExtraction
from fidp_contracts.doctypes.invoice import InvoiceExtraction
from fidp_contracts.evaluation import EvalDataset
from fidp_core.validation import validate_bank_statement, validate_invoice
from fidp_eval.runner import run_benchmark
from fidp_eval.synthetic.invoice import generate_invoice_dataset
from fidp_eval.synthetic.statement import generate_statement_dataset

DATASETS_DIR = Path("eval/datasets")


@pytest.fixture(scope="module", autouse=True)
def ensure_gold_datasets():
    """Ensure evaluation datasets exist before running regression tests."""
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    if not (DATASETS_DIR / "bank_statement_gold.json").exists():
        generate_statement_dataset(DATASETS_DIR)
    if not (DATASETS_DIR / "invoice_gold.json").exists():
        generate_invoice_dataset(DATASETS_DIR)


def test_bank_statement_gold_regression_gate():
    """CI Gate: Bank statement alignment precision >= 95% and coverage >= 90%."""
    dataset_file = DATASETS_DIR / "bank_statement_gold.json"
    dataset = EvalDataset.model_validate_json(dataset_file.read_text(encoding="utf-8"))

    cfg = AlignerConfig()
    eval_run = run_benchmark(dataset, DATASETS_DIR, cfg=cfg, iou_threshold=0.5)
    agg = eval_run.aggregate

    assert agg.link_precision >= 0.95, (
        f"Bank statement precision regressed: {agg.link_precision:.2%} < 95%"
    )
    assert agg.coverage >= 0.90, f"Bank statement coverage regressed: {agg.coverage:.2%} < 90%"
    assert agg.mean_iou >= 0.70, f"Bank statement IoU regressed: {agg.mean_iou:.2f} < 0.70"

    # Verify arithmetic validation checks on ground-truth extraction
    for c in dataset.cases:
        stmt = BankStatementExtraction.model_validate(c.truth.expected_extraction)
        report = validate_bank_statement(stmt)
        assert report.passed, f"Arithmetic validation failed on bank statement case: {c.case_id}"


def test_invoice_gold_regression_gate():
    """CI Gate: Invoice alignment precision >= 90%, recall >= 85%, and row match >= 90%."""
    dataset_file = DATASETS_DIR / "invoice_gold.json"
    dataset = EvalDataset.model_validate_json(dataset_file.read_text(encoding="utf-8"))

    cfg = AlignerConfig()
    eval_run = run_benchmark(dataset, DATASETS_DIR, cfg=cfg, iou_threshold=0.5)
    agg = eval_run.aggregate

    assert agg.link_precision >= 0.90, (
        f"Invoice link precision regressed: {agg.link_precision:.2%} < 90%"
    )
    assert agg.link_recall >= 0.85, f"Invoice link recall regressed: {agg.link_recall:.2%} < 85%"
    assert agg.mean_iou >= 0.70, f"Invoice mean IoU regressed: {agg.mean_iou:.2f} < 0.70"

    if agg.row_match_rate is not None:
        assert agg.row_match_rate >= 0.90, (
            f"Invoice line-item match regressed: {agg.row_match_rate:.2%} < 90%"
        )

    # Verify arithmetic validation checks on ground-truth extraction
    for c in dataset.cases:
        inv = InvoiceExtraction.model_validate(c.truth.expected_extraction)
        report = validate_invoice(inv)
        assert report.passed, f"Arithmetic validation failed on invoice case: {c.case_id}"
