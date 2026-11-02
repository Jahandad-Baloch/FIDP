# apps/api/src/fidp_api/db/seed.py
"""Development database seeder: populates realistic demo documents and extractions."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal

from fidp_contracts.artifacts import Artifact, ArtifactKind
from fidp_contracts.common import new_id, new_node_id
from fidp_contracts.doctypes.bank_statement import (
    BankStatementExtraction,
    BankStatementResult,
    Transaction,
)
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.doctypes.invoice import (
    InvoiceExtraction,
    InvoiceLineItem,
    InvoiceResult,
)
from fidp_contracts.documents import (
    DetectedType,
    DocumentRecord,
    DocumentStatus,
    ReviewSummary,
)
from fidp_contracts.pipeline.kinds import NodeKind, NodeStatus
from fidp_contracts.pipeline.runs import (
    NodeMetrics,
    PipelineNodeState,
    PipelineRun,
    RunConfigSnapshot,
)
from fidp_contracts.provenance import Link, LinkStatus, ProvenanceMap, Span
from fidp_contracts.results import (
    Approval,
    ApprovalStatus,
    CheckStatus,
    Correction,
    CorrectionOp,
    DocumentInfo,
    FieldMeta,
    ReviewState,
    Severity,
    ValidationCheck,
    ValidationReport,
)
from fidp_contracts.settings import (
    HitlPolicy,
    LlmProvider,
    LlmSelection,
    Role,
    UiPreferences,
    UserProfile,
    UserSettings,
)
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy.orm import Session

from fidp_api.db.base import Base
from fidp_api.db.mapping import (
    artifact_to_row,
    corrections_to_rows,
    document_to_row,
    result_to_row,
    run_to_rows,
    settings_to_row,
    user_to_row,
)
from fidp_api.db.models import UserRow
from fidp_api.db.session import SessionLocal, engine
from fidp_api.settings import get_settings
from fidp_api.storage import LocalStorage

NOW = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)


def _make_dummy_pdf(text: str) -> bytes:
    """Generate a minimal valid 1-page PDF stream."""
    import io

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, 750, text)
    c.setFont("Helvetica", 10)
    c.drawString(50, 720, f"Generated demo document at {NOW.isoformat()}")
    c.save()
    return buf.getvalue()


def seed_database(session: Session) -> None:
    """Seed users, settings, documents, results, and pipeline runs."""
    settings = get_settings()
    storage = LocalStorage(settings.storage_dir)

    print("--> 1. Seeding default admin user & preferences...")
    user_id = "usr_admin_default"
    existing_user = session.get(UserRow, user_id)
    if not existing_user:
        user_prof = UserProfile(
            user_id=user_id,
            display_name="Enterprise Operator",
            email="operator@fidp.internal",
            role=Role.ADMIN,
        )
        session.add(user_to_row(user_prof, NOW))
        session.flush()

        user_settings = UserSettings(
            user_id=user_id,
            default_document_type="auto",
            llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-4o-mini"),
            hitl=HitlPolicy(confidence_threshold=0.85, auto_approve_when_clean=False),
            ui=UiPreferences(theme="dark", show_confidence_badges=True),
            updated_at=NOW,
        )
        session.add(settings_to_row(user_settings))
        session.flush()

    print("--> 2. Seeding Bank Statement (Needs Review with Arithmetic Mismatch)...")
    doc1_id = "doc_scotiabank_apr2023"
    run1_id = "run_scotia_001"
    res1_id = "res_scotia_v1"

    pdf_bytes1 = _make_dummy_pdf("Scotiabank Commercial Account Statement")
    uri1 = storage.put(user_id, pdf_bytes1, "pdf")
    sha1 = hashlib.sha256(pdf_bytes1).hexdigest()

    art1_id = new_id("art")
    session.add(
        artifact_to_row(
            Artifact(
                artifact_id=art1_id,
                document_id=doc1_id,
                run_id=run1_id,
                kind=ArtifactKind.SOURCE_PDF,
                storage_uri=uri1,
                sha256=sha1,
                size_bytes=len(pdf_bytes1),
                content_type="application/pdf",
                created_at=NOW,
            )
        )
    )

    doc1 = DocumentRecord(
        document_id=doc1_id,
        user_id=user_id,
        filename="Scotiabank_Statement_April_2023.pdf",
        size_bytes=len(pdf_bytes1),
        sha256=sha1,
        source_artifact_id=art1_id,
        priority=5,
        page_count=2,
        requested_type=DocumentType.BANK_STATEMENT,
        detected_type=DetectedType(type=DocumentType.BANK_STATEMENT, confidence=0.98),
        status=DocumentStatus.NEEDS_REVIEW,
        current_run_id=run1_id,
        current_result_id=res1_id,
        current_result_version=1,
        review_summary=ReviewSummary(pending=2, low_confidence=1, failed_checks=1),
        uploaded_at=NOW,
        updated_at=NOW,
    )
    session.add(document_to_row(doc1))

    # Node ids
    n1, n2, n3 = new_node_id(), new_node_id(), new_node_id()

    stmt_result = BankStatementResult(
        result_id=res1_id,
        document_id=doc1_id,
        run_id=run1_id,
        version=1,
        schema_version="1.0",
        created_at=NOW,
        created_by="system",
        document_info=DocumentInfo(
            issuer="Scotiabank",
            currency="CAD",
            document_date=date(2023, 5, 17),
            identifiers={"account_number": "90266 03346 85"},
        ),
        extraction=BankStatementExtraction(
            institution="Scotiabank",
            account_holder="MR JAHANDAD JAHANDAD",
            account_number_masked="90266 03346 85",
            currency="CAD",
            period_start=date(2023, 4, 18),
            period_end=date(2023, 5, 17),
            opening_balance=Decimal("2620.34"),
            closing_balance=Decimal("965.17"),
            total_withdrawals=Decimal("3028.27"),
            total_deposits=Decimal("1373.10"),
            transactions=[
                Transaction(
                    date=date(2023, 4, 24),
                    description="MB-Transfer to Credit Card",
                    withdrawal=Decimal("344.22"),
                    balance=Decimal("2276.12"),
                ),
                Transaction(
                    date=date(2023, 5, 1),
                    description="Payroll dep. University of Ottawa",
                    deposit=Decimal("680.92"),
                    balance=Decimal("2957.04"),
                ),
                Transaction(
                    date=date(2023, 5, 1),
                    description="Interac E-Transfer Withdrawal",
                    withdrawal=Decimal("1300.00"),
                    balance=Decimal("1657.04"),
                ),
            ],
        ),
        validation=ValidationReport(
            checks=[
                ValidationCheck(
                    id="balance_chain",
                    status=CheckStatus.FAILED,
                    severity=Severity.ERROR,
                    message="Calculated running balance differs from printed balance.",
                    pointers=["/transactions/0/withdrawal", "/transactions/0/balance"],
                    expected="2276.12",
                    actual="2270.00",
                ),
                ValidationCheck(
                    id="summary_totals",
                    status=CheckStatus.PASSED,
                    severity=Severity.ERROR,
                    message="Opening - withdrawals + deposits reconciles with closing balance.",
                ),
            ]
        ),
        field_meta={
            "/transactions/0/withdrawal": FieldMeta(
                node_id=n1, confidence=0.72, review_state=ReviewState.PENDING
            ),
            "/transactions/0/balance": FieldMeta(
                node_id=n2, confidence=0.99, review_state=ReviewState.PENDING
            ),
            "/closing_balance": FieldMeta(
                node_id=n3, confidence=0.98, review_state=ReviewState.CONFIRMED
            ),
        },
        node_ids={
            "/transactions/0/withdrawal": n1,
            "/transactions/0/balance": n2,
            "/closing_balance": n3,
        },
        provenance=ProvenanceMap(
            links={
                "/transactions/0/withdrawal": Link(
                    node_id=n1,
                    status=LinkStatus.FUZZY,
                    confidence=0.72,
                    spans=[
                        Span(
                            page=1,
                            word_ids=["p1w34"],
                            rects=[(300.0, 320.0, 344.0, 330.0)],
                        )
                    ],
                ),
                "/transactions/0/balance": Link(
                    node_id=n2,
                    status=LinkStatus.EXACT,
                    confidence=0.99,
                    spans=[
                        Span(
                            page=1,
                            word_ids=["p1w35"],
                            rects=[(430.0, 320.0, 475.0, 330.0)],
                        )
                    ],
                ),
                "/closing_balance": Link(
                    node_id=n3,
                    status=LinkStatus.EXACT,
                    confidence=0.98,
                    spans=[
                        Span(
                            page=1,
                            word_ids=["p1w12"],
                            rects=[(300.0, 249.0, 345.0, 259.0)],
                        )
                    ],
                ),
            }
        ),
        corrections=[
            Correction(
                id="corr_demo_1",
                pointer="/transactions/0/withdrawal",
                node_id=n1,
                op=CorrectionOp.REPLACE,
                old="340.00",
                new="344.22",
                user_id=user_id,
                at=NOW,
                reason="OCR error correction",
            )
        ],
    )
    session.add(result_to_row(stmt_result))
    for c in corrections_to_rows(stmt_result):
        session.add(c)

    # Seed Run Row
    run1 = PipelineRun(
        run_id=run1_id,
        document_id=doc1_id,
        config=RunConfigSnapshot(
            document_type=DocumentType.BANK_STATEMENT,
            schema_version="1.0",
            pipeline_id="bank_statement.default",
            llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-4o-mini"),
            hitl=HitlPolicy(),
        ),
        status=NodeStatus.WAITING_HUMAN,
        started_at=NOW,
        triggered_by="operator",
        nodes=[
            PipelineNodeState(
                node_id="ingest",
                kind=NodeKind.INGEST,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=45),
            ),
            PipelineNodeState(
                node_id="geometry",
                kind=NodeKind.GEOMETRY,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=210),
            ),
            PipelineNodeState(
                node_id="classify",
                kind=NodeKind.CLASSIFY,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=65),
            ),
            PipelineNodeState(
                node_id="extract",
                kind=NodeKind.EXTRACT,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(
                    latency_ms=850, tokens_in=1250, tokens_out=380, cost_usd=0.00041
                ),
            ),
            PipelineNodeState(
                node_id="align",
                kind=NodeKind.ALIGN,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=18),
            ),
            PipelineNodeState(
                node_id="validate",
                kind=NodeKind.VALIDATE,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=5),
            ),
            PipelineNodeState(
                node_id="hitl_gate",
                kind=NodeKind.HITL_GATE,
                status=NodeStatus.WAITING_HUMAN,
                metrics=NodeMetrics(latency_ms=2),
            ),
        ],
    )
    head1, nodes1 = run_to_rows(run1)
    session.add(head1)
    session.add_all(nodes1)

    print("--> 3. Seeding Commercial Invoice (Approved with Line Items)...")
    doc2_id = "doc_acme_inv_2026_9042"
    run2_id = "run_acme_002"
    res2_id = "res_acme_v1"

    pdf_bytes2 = _make_dummy_pdf("Acme Global Solutions - Tax Invoice #INV-2026-9042")
    uri2 = storage.put(user_id, pdf_bytes2, "pdf")
    sha2 = hashlib.sha256(pdf_bytes2).hexdigest()

    art2_id = new_id("art")
    session.add(
        artifact_to_row(
            Artifact(
                artifact_id=art2_id,
                document_id=doc2_id,
                run_id=run2_id,
                kind=ArtifactKind.SOURCE_PDF,
                storage_uri=uri2,
                sha256=sha2,
                size_bytes=len(pdf_bytes2),
                content_type="application/pdf",
                created_at=NOW,
            )
        )
    )

    doc2 = DocumentRecord(
        document_id=doc2_id,
        user_id=user_id,
        filename="Acme_Invoice_INV-2026-9042.pdf",
        size_bytes=len(pdf_bytes2),
        sha256=sha2,
        source_artifact_id=art2_id,
        priority=2,
        page_count=1,
        requested_type=DocumentType.INVOICE,
        detected_type=DetectedType(type=DocumentType.INVOICE, confidence=0.99),
        status=DocumentStatus.APPROVED,
        current_run_id=run2_id,
        current_result_id=res2_id,
        current_result_version=1,
        review_summary=ReviewSummary(pending=0, low_confidence=0, failed_checks=0),
        uploaded_at=NOW,
        updated_at=NOW,
    )
    session.add(document_to_row(doc2))

    inv_result = InvoiceResult(
        result_id=res2_id,
        document_id=doc2_id,
        run_id=run2_id,
        version=1,
        schema_version="1.0",
        created_at=NOW,
        created_by="system",
        document_info=DocumentInfo(
            issuer="Acme Global Solutions Inc.",
            currency="USD",
            document_date=date(2026, 3, 1),
            identifiers={"invoice_number": "INV-2026-9042"},
        ),
        extraction=InvoiceExtraction(
            vendor_name="Acme Global Solutions Inc.",
            invoice_number="INV-2026-9042",
            invoice_date=date(2026, 3, 1),
            due_date=date(2026, 3, 31),
            currency="USD",
            subtotal=Decimal("1665.50"),
            tax_total=Decimal("216.52"),
            total=Decimal("1882.02"),
            line_items=[
                InvoiceLineItem(
                    description="Standard Cloud Compute Instance (c5.large)",
                    quantity=Decimal("2"),
                    unit_price=Decimal("85.00"),
                    amount=Decimal("170.00"),
                ),
                InvoiceLineItem(
                    description="Managed PostgreSQL Database Storage",
                    quantity=Decimal("1"),
                    unit_price=Decimal("125.50"),
                    amount=Decimal("125.50"),
                ),
                InvoiceLineItem(
                    description="DevOps Cloud Architecture Consulting",
                    quantity=Decimal("9"),
                    unit_price=Decimal("150.00"),
                    amount=Decimal("1350.00"),
                ),
            ],
        ),
        validation=ValidationReport(
            checks=[
                ValidationCheck(
                    id="invoice_totals",
                    status=CheckStatus.PASSED,
                    severity=Severity.ERROR,
                    message="Invoice totals reconcile.",
                ),
                ValidationCheck(
                    id="line_item_math",
                    status=CheckStatus.PASSED,
                    severity=Severity.WARNING,
                    message="All line item amounts agree with quantity * unit price.",
                ),
                ValidationCheck(
                    id="invoice_dates",
                    status=CheckStatus.PASSED,
                    severity=Severity.WARNING,
                    message="Due date is on or after invoice date.",
                ),
            ]
        ),
        approval=Approval(status=ApprovalStatus.APPROVED, by="operator", at=NOW),
    )
    session.add(result_to_row(inv_result))

    session.commit()
    print("✅ Database successfully seeded with demo documents and extractions.")


def main() -> None:
    print("--> Initializing schema on database...")
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as session:
        seed_database(session)


if __name__ == "__main__":
    main()
