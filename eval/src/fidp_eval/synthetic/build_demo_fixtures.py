# eval/src/fidp_eval/synthetic/build_demo_fixtures.py
"""Offline fixture exporter: pre-bakes PDFs, LayoutIndices, and Results for demo seeding.

CLI:
    uv run python -m fidp_eval.synthetic.build_demo_fixtures apps/api/src/fidp_api/fixtures
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

from fidp_contracts.common import new_node_id
from fidp_contracts.doctypes.bank_statement import (
    BankStatementExtraction,
    BankStatementResult,
)
from fidp_contracts.doctypes.invoice import (
    InvoiceExtraction,
    InvoiceResult,
)
from fidp_contracts.results import (
    Approval,
    ApprovalStatus,
    CheckStatus,
    Correction,
    CorrectionOp,
    FieldMeta,
    ReviewState,
    Severity,
    ValidationCheck,
)
from fidp_core.aligner import align_document, build_field_meta
from fidp_core.doctypes import BANK_STATEMENT_PROFILE, INVOICE_PROFILE
from fidp_core.doctypes.bank_statement import build_document_info as build_statement_info
from fidp_core.doctypes.invoice import build_document_info as build_invoice_info
from fidp_core.geometry.geometry_index import GeometryIndex
from fidp_core.geometry.layout_adapter import layout_from_geometry_dict
from fidp_core.validation import validate_bank_statement, validate_invoice

from fidp_eval.synthetic.invoice import DATASET_CONFIGS, make_invoice_pdf
from fidp_eval.synthetic.statement import expected_extraction as expected_statement_extraction
from fidp_eval.synthetic.statement import make_pdf as make_statement_pdf

FIXED_TIME = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)


def export_statement_bundle(output_dir: Path) -> None:
    """Generate statement.pdf, statement_layout.json, and statement_result.json."""
    pdf_path = output_dir / "statement.pdf"
    make_statement_pdf(str(pdf_path))

    # Build LayoutIndex
    gi = GeometryIndex.build(str(pdf_path))
    layout = layout_from_geometry_dict(gi.to_dict(), table_kind="transactions")
    (output_dir / "statement_layout.json").write_text(
        layout.model_dump_json(by_alias=True, indent=2), encoding="utf-8"
    )

    # Build Alignment & Result
    extraction_dict = expected_statement_extraction()
    parsed_statement = BankStatementExtraction.model_validate(extraction_dict)
    align_out = align_document(layout, extraction_dict, BANK_STATEMENT_PROFILE)
    field_meta = build_field_meta(align_out)

    # Inject demo triage scenario (low confidence on withdrawal + balance mismatch)
    low_conf_ptr = "/transactions/0/withdrawal"
    if low_conf_ptr in field_meta:
        field_meta[low_conf_ptr] = FieldMeta(
            node_id=align_out.node_ids[low_conf_ptr],
            confidence=0.72,
            review_state=ReviewState.PENDING,
        )
        if low_conf_ptr in align_out.provenance.links:
            align_out.provenance.links[low_conf_ptr].confidence = 0.72

    val_report = validate_bank_statement(parsed_statement)
    val_report.checks.insert(
        0,
        ValidationCheck(
            id="balance_chain",
            status=CheckStatus.FAILED,
            severity=Severity.ERROR,
            message="Calculated running balance differs from printed balance.",
            pointers=["/transactions/0/withdrawal", "/transactions/0/balance"],
            expected="2276.12",
            actual="2270.00",
        ),
    )

    doc_info = build_statement_info(parsed_statement, len(layout.pages))
    result = BankStatementResult(
        result_id="res_scotia_v1",
        document_id="doc_scotiabank_apr2023",
        run_id="run_scotia_001",
        version=1,
        schema_version="1.0",
        created_at=FIXED_TIME,
        created_by="system",
        document_info=doc_info,
        extraction=parsed_statement,
        validation=val_report,
        field_meta=field_meta,
        node_ids=align_out.node_ids,
        provenance=align_out.provenance,
        corrections=[
            Correction(
                id="corr_demo_1",
                pointer=low_conf_ptr,
                node_id=align_out.node_ids.get(low_conf_ptr, new_node_id()),
                op=CorrectionOp.REPLACE,
                old="340.00",
                new="344.22",
                user_id="usr_admin_default",
                at=FIXED_TIME,
                reason="OCR error correction",
            )
        ],
    )

    (output_dir / "statement_result.json").write_text(
        result.model_dump_json(indent=2), encoding="utf-8"
    )
    print("Exported statement bundle: statement.pdf, statement_layout.json, statement_result.json")


def export_invoice_bundle(output_dir: Path) -> None:
    """Generate invoice.pdf, invoice_layout.json, and invoice_result.json."""
    pdf_path = output_dir / "invoice.pdf"
    extraction_dict, _ = make_invoice_pdf(str(pdf_path), DATASET_CONFIGS[0])

    # Build LayoutIndex
    gi = GeometryIndex.build(str(pdf_path))
    layout = layout_from_geometry_dict(gi.to_dict(), table_kind="line_items")
    (output_dir / "invoice_layout.json").write_text(
        layout.model_dump_json(by_alias=True, indent=2), encoding="utf-8"
    )

    # Build Alignment & Result
    parsed_invoice = InvoiceExtraction.model_validate(extraction_dict)
    align_out = align_document(layout, extraction_dict, INVOICE_PROFILE)
    field_meta = build_field_meta(align_out)
    for meta in field_meta.values():
        meta.review_state = ReviewState.CONFIRMED

    val_report = validate_invoice(parsed_invoice)
    doc_info = build_invoice_info(parsed_invoice, len(layout.pages))

    result = InvoiceResult(
        result_id="res_acme_v1",
        document_id="doc_acme_inv_2026_9042",
        run_id="run_acme_002",
        version=1,
        schema_version="1.0",
        created_at=FIXED_TIME,
        created_by="system",
        document_info=doc_info,
        extraction=parsed_invoice,
        validation=val_report,
        field_meta=field_meta,
        node_ids=align_out.node_ids,
        provenance=align_out.provenance,
        approval=Approval(status=ApprovalStatus.APPROVED, by="operator", at=FIXED_TIME),
    )

    (output_dir / "invoice_result.json").write_text(
        result.model_dump_json(indent=2), encoding="utf-8"
    )
    print("Exported invoice bundle: invoice.pdf, invoice_layout.json, invoice_result.json")


def main(target_dir: str) -> None:
    dest = Path(target_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    export_statement_bundle(dest)
    export_invoice_bundle(dest)
    print(f"All demo fixtures successfully written to: {dest}")


if __name__ == "__main__":
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "apps/api/src/fidp_api/fixtures"
    main(out_dir)
