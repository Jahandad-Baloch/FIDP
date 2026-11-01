# eval/tests/test_invoice_benchmark.py
"""Milestone 6 Gate B Verification: Invoice Evaluation Harness Benchmark."""

from pathlib import Path
from typing import Any

import pytest
from fidp_contracts.alignment import AlignerConfig
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.evaluation import EvalDataset
from fidp_eval.report import render_markdown
from fidp_eval.runner import aggregate, run_case
from fidp_eval.synthetic.invoice import build_synthetic_invoice_case


@pytest.fixture(scope="module")
def invoice_benchmark_case(tmp_path_factory) -> tuple[Path, Any]:
    temp_dir = tmp_path_factory.mktemp("eval_invoices")
    pdf_path = temp_dir / "synthetic_acme_invoice.pdf"
    case = build_synthetic_invoice_case(pdf_path)
    return pdf_path, case


def test_invoice_alignment_benchmark_thresholds(invoice_benchmark_case):
    """Assert precision >= 90%, recall >= 85%, row match >= 92%, and IoU >= 0.70."""
    pdf_path, case = invoice_benchmark_case
    cfg = AlignerConfig()

    result = run_case(case, pdf_path, cfg, iou_threshold=0.5)
    metrics = result.metrics

    # Precision & Recall Gate Check
    assert metrics.link_precision >= 0.90, f"Link precision {metrics.link_precision:.2%} < 90%"
    assert metrics.link_recall >= 0.85, f"Link recall {metrics.link_recall:.2%} < 85%"

    # Mean IoU Gate Check
    assert metrics.mean_iou >= 0.70, f"Mean IoU {metrics.mean_iou:.2f} < 0.70"

    # Line item match rate
    if metrics.row_match_rate is not None:
        assert metrics.row_match_rate >= 0.92, f"Row match rate {metrics.row_match_rate:.2%} < 92%"


def test_markdown_scorecard_generation(invoice_benchmark_case, tmp_path):
    """Verify evaluation scorecard generation in Markdown format."""
    pdf_path, case = invoice_benchmark_case
    cfg = AlignerConfig()
    result = run_case(case, pdf_path, cfg, iou_threshold=0.5)

    dataset = EvalDataset(
        dataset_id="ds_m6_synthetic_invoices",
        name="M6 Synthetic Invoices Benchmark",
        document_type=DocumentType.INVOICE,
        version="1.0",
        created_at=case.truth.expected_extraction.get("invoice_date", "2026-03-01"),
        cases=[case],
    )

    from fidp_contracts.common import new_id, utcnow
    from fidp_contracts.evaluation import EvalRun

    run = EvalRun(
        run_id=new_id("eval"),
        dataset_id=dataset.dataset_id,
        started_at=utcnow(),
        finished_at=utcnow(),
        aligner=cfg,
        iou_threshold=0.5,
        aggregate=aggregate([result]),
        cases=[result],
    )

    report_md = render_markdown(run)

    # Scorecard structural verification
    assert "### Evaluation" in report_md
    assert "Link precision" in report_md
    assert "mean IoU" in report_md
    assert "| Field type | Links | Linked | Correct | Precision | Recall |" in report_md
    assert "amount" in report_md
    assert "text" in report_md

    # Persist scorecard artifact
    out_file = tmp_path / "m6_invoice_benchmark.md"
    out_file.write_text(report_md, encoding="utf-8")
    assert out_file.exists() and len(out_file.read_text()) > 100
