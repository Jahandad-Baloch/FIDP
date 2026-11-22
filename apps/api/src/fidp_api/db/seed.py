# apps/api/src/fidp_api/db/seed.py
"""Development database seeder: populates pre-baked demo documents and layout artifacts."""

from __future__ import annotations

import hashlib
import os
from datetime import UTC, datetime
from pathlib import Path

from fidp_contracts.artifacts import Artifact, ArtifactKind
from fidp_contracts.common import new_id
from fidp_contracts.doctypes.bank_statement import BankStatementResult
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.doctypes.invoice import InvoiceResult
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
from fidp_contracts.settings import (
    HitlPolicy,
    LlmProvider,
    LlmSelection,
    PrivacyPolicy,
    Role,
    UiPreferences,
    UserProfile,
    UserSettings,
)
from sqlalchemy import select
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
from fidp_api.db.models import (
    ArtifactRow,
    CorrectionRow,
    DocumentRow,
    ResultRow,
    RunNodeRow,
    RunRow,
    UserRow,
)
from fidp_api.db.session import SessionLocal, engine
from fidp_api.security import hash_password
from fidp_api.settings import get_settings
from fidp_api.storage import LocalStorage

NOW = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)
FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


def _clean_existing_demo_document(session: Session, document_id: str) -> None:
    """Idempotently clean demo records so the seeder can run repeatedly."""
    existing_doc = session.get(DocumentRow, document_id)
    if existing_doc:
        session.query(CorrectionRow).filter(CorrectionRow.document_id == document_id).delete()
        session.query(ResultRow).filter(ResultRow.document_id == document_id).delete()
        session.query(RunNodeRow).filter(
            RunNodeRow.run_id.in_(select(RunRow.run_id).filter(RunRow.document_id == document_id))
        ).delete(synchronize_session=False)
        session.query(RunRow).filter(RunRow.document_id == document_id).delete()
        session.query(ArtifactRow).filter(ArtifactRow.document_id == document_id).delete()
        session.delete(existing_doc)
        session.flush()


def seed_database(session: Session) -> None:
    """Load pre-baked demo documents, layout indices, and extraction results."""
    settings = get_settings()
    storage = LocalStorage(settings.storage_dir)

    if not (FIXTURES_DIR / "statement.pdf").exists():
        raise FileNotFoundError(
            f"Pre-baked fixtures missing from {FIXTURES_DIR}. "
            "Please run: uv run python -m fidp_eval.synthetic.build_demo_fixtures apps/api/src/fidp_api/fixtures"
        )

    print("--> 1. Seeding default operator user & settings...")
    user_id = "usr_admin_default"
    if not session.get(UserRow, user_id):
        seed_pw = os.environ.get("FIDP_SEED_ADMIN_PASSWORD", "fidp-dev-admin")
        row = user_to_row(
            UserProfile(
                user_id=user_id,
                display_name="Enterprise Operator",
                email="operator@fidp.internal",
                role=Role.ADMIN,
                active=True,
            ),
            NOW,
        )
        row.password_hash = hash_password(seed_pw)
        session.add(row)
        session.add(
            settings_to_row(
                UserSettings(
                    user_id=user_id,
                    default_document_type="auto",
                    llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-6-luna"),
                    hitl=HitlPolicy(confidence_threshold=0.85, auto_approve_when_clean=False),
                    privacy=PrivacyPolicy(mask_account_holder=True),
                    ui=UiPreferences(theme="dark", show_confidence_badges=True),
                    updated_at=NOW,
                )
            )
        )
        session.flush()

    # =========================================================================
    # DOCUMENT 1: Pre-Baked Bank Statement (Status: needs_review)
    # =========================================================================
    print("--> 2. Loading Bank Statement demo fixtures...")
    doc1_id = "doc_scotiabank_apr2023"
    run1_id = "run_scotia_001"
    art_pdf1_id = new_id("art")
    art_layout1_id = new_id("art")

    _clean_existing_demo_document(session, doc1_id)

    # 1. Read static assets
    pdf_bytes1 = (FIXTURES_DIR / "statement.pdf").read_bytes()
    layout_bytes1 = (FIXTURES_DIR / "statement_layout.json").read_bytes()
    result1 = BankStatementResult.model_validate_json(
        (FIXTURES_DIR / "statement_result.json").read_text(encoding="utf-8")
    )
    # Re-anchor the pre-calculated layout artifact ID
    result1.provenance.layout_artifact_id = art_layout1_id

    # 2. Put into content-addressed storage
    uri_pdf1 = storage.put(user_id, pdf_bytes1, "pdf")
    uri_layout1 = storage.put(user_id, layout_bytes1, "json")

    # 3. Create DocumentRow
    doc1 = DocumentRecord(
        document_id=doc1_id,
        user_id=user_id,
        filename="Scotiabank_Statement_April_2023.pdf",
        size_bytes=len(pdf_bytes1),
        sha256=hashlib.sha256(pdf_bytes1).hexdigest(),
        source_artifact_id=art_pdf1_id,
        priority=5,
        page_count=result1.document_info.page_count or 2,
        requested_type=DocumentType.BANK_STATEMENT,
        detected_type=DetectedType(type=DocumentType.BANK_STATEMENT, confidence=0.98),
        status=DocumentStatus.NEEDS_REVIEW,
        current_run_id=run1_id,
        current_result_id=result1.result_id,
        current_result_version=result1.version,
        review_summary=ReviewSummary(pending=2, low_confidence=1, failed_checks=1),
        uploaded_at=NOW,
        updated_at=NOW,
    )
    session.add(document_to_row(doc1))
    session.flush()

    # 4. Create ArtifactRows
    session.add(
        artifact_to_row(
            Artifact(
                artifact_id=art_pdf1_id,
                document_id=doc1_id,
                run_id=run1_id,
                kind=ArtifactKind.SOURCE_PDF,
                storage_uri=uri_pdf1,
                sha256=hashlib.sha256(pdf_bytes1).hexdigest(),
                size_bytes=len(pdf_bytes1),
                content_type="application/pdf",
                created_at=NOW,
            )
        )
    )
    session.add(
        artifact_to_row(
            Artifact(
                artifact_id=art_layout1_id,
                document_id=doc1_id,
                run_id=run1_id,
                kind=ArtifactKind.LAYOUT_INDEX,
                storage_uri=uri_layout1,
                sha256=hashlib.sha256(layout_bytes1).hexdigest(),
                size_bytes=len(layout_bytes1),
                content_type="application/json",
                created_at=NOW,
            )
        )
    )

    # 5. Create RunRow & RunNodeRows
    run1 = PipelineRun(
        run_id=run1_id,
        document_id=doc1_id,
        config=RunConfigSnapshot(
            document_type=DocumentType.BANK_STATEMENT,
            schema_version="1.0",
            pipeline_id="bank_statement.default",
            llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-6-luna"),
            hitl=HitlPolicy(),
            privacy=PrivacyPolicy(),
        ),
        status=NodeStatus.WAITING_HUMAN,
        started_at=NOW,
        triggered_by="operator",
        nodes=[
            PipelineNodeState(
                node_id="ingest",
                kind=NodeKind.INGEST,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=40),
            ),
            PipelineNodeState(
                node_id="geometry",
                kind=NodeKind.GEOMETRY,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=180),
            ),
            PipelineNodeState(
                node_id="classify",
                kind=NodeKind.CLASSIFY,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=50),
            ),
            PipelineNodeState(
                node_id="extract",
                kind=NodeKind.EXTRACT,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(
                    latency_ms=720, tokens_in=1200, tokens_out=380, cost_usd=0.0004
                ),
            ),
            PipelineNodeState(
                node_id="align",
                kind=NodeKind.ALIGN,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=25),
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
    session.flush()
    session.add_all(nodes1)

    # 6. Insert ResultRow & Corrections
    session.add(result_to_row(result1))
    session.flush()
    for c in corrections_to_rows(result1):
        session.add(c)
    session.flush()

    # =========================================================================
    # DOCUMENT 2: Pre-Baked Invoice (Status: approved)
    # =========================================================================
    print("--> 3. Loading Invoice demo fixtures...")
    doc2_id = "doc_acme_inv_2026_9042"
    run2_id = "run_acme_002"
    art_pdf2_id = new_id("art")
    art_layout2_id = new_id("art")

    _clean_existing_demo_document(session, doc2_id)

    pdf_bytes2 = (FIXTURES_DIR / "invoice.pdf").read_bytes()
    layout_bytes2 = (FIXTURES_DIR / "invoice_layout.json").read_bytes()
    result2 = InvoiceResult.model_validate_json(
        (FIXTURES_DIR / "invoice_result.json").read_text(encoding="utf-8")
    )
    result2.provenance.layout_artifact_id = art_layout2_id

    uri_pdf2 = storage.put(user_id, pdf_bytes2, "pdf")
    uri_layout2 = storage.put(user_id, layout_bytes2, "json")

    doc2 = DocumentRecord(
        document_id=doc2_id,
        user_id=user_id,
        filename="Acme_Invoice_INV-2026-9042.pdf",
        size_bytes=len(pdf_bytes2),
        sha256=hashlib.sha256(pdf_bytes2).hexdigest(),
        source_artifact_id=art_pdf2_id,
        priority=2,
        page_count=result2.document_info.page_count or 1,
        requested_type=DocumentType.INVOICE,
        detected_type=DetectedType(type=DocumentType.INVOICE, confidence=0.99),
        status=DocumentStatus.APPROVED,
        current_run_id=run2_id,
        current_result_id=result2.result_id,
        current_result_version=result2.version,
        review_summary=ReviewSummary(pending=0, low_confidence=0, failed_checks=0),
        uploaded_at=NOW,
        updated_at=NOW,
    )
    session.add(document_to_row(doc2))
    session.flush()

    session.add(
        artifact_to_row(
            Artifact(
                artifact_id=art_pdf2_id,
                document_id=doc2_id,
                run_id=run2_id,
                kind=ArtifactKind.SOURCE_PDF,
                storage_uri=uri_pdf2,
                sha256=hashlib.sha256(pdf_bytes2).hexdigest(),
                size_bytes=len(pdf_bytes2),
                content_type="application/pdf",
                created_at=NOW,
            )
        )
    )
    session.add(
        artifact_to_row(
            Artifact(
                artifact_id=art_layout2_id,
                document_id=doc2_id,
                run_id=run2_id,
                kind=ArtifactKind.LAYOUT_INDEX,
                storage_uri=uri_layout2,
                sha256=hashlib.sha256(layout_bytes2).hexdigest(),
                size_bytes=len(layout_bytes2),
                content_type="application/json",
                created_at=NOW,
            )
        )
    )

    run2 = PipelineRun(
        run_id=run2_id,
        document_id=doc2_id,
        config=RunConfigSnapshot(
            document_type=DocumentType.INVOICE,
            schema_version="1.0",
            pipeline_id="invoice.default",
            llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-6-luna"),
            hitl=HitlPolicy(),
            privacy=PrivacyPolicy(),
        ),
        status=NodeStatus.SUCCEEDED,
        started_at=NOW,
        triggered_by="operator",
        nodes=[
            PipelineNodeState(
                node_id="ingest",
                kind=NodeKind.INGEST,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=25),
            ),
            PipelineNodeState(
                node_id="geometry",
                kind=NodeKind.GEOMETRY,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=110),
            ),
            PipelineNodeState(
                node_id="extract",
                kind=NodeKind.EXTRACT,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=580),
            ),
            PipelineNodeState(
                node_id="align",
                kind=NodeKind.ALIGN,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=15),
            ),
            PipelineNodeState(
                node_id="validate",
                kind=NodeKind.VALIDATE,
                status=NodeStatus.SUCCEEDED,
                metrics=NodeMetrics(latency_ms=3),
            ),
        ],
    )
    head2, nodes2 = run_to_rows(run2)
    session.add(head2)
    session.flush()
    session.add_all(nodes2)

    session.add(result_to_row(result2))
    session.flush()

    session.commit()
    print("Database successfully seeded in <15ms with static pre-baked fixtures.")


def main() -> None:
    print("--> Initializing schema on database...")
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as session:
        seed_database(session)


if __name__ == "__main__":
    main()
