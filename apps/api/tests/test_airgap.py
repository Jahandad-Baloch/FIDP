# apps/api/tests/test_airgap.py
"""Test air-gap enforcement: verify zero outbound network calls to third-party AI providers."""

import hashlib
import io
import socket
from collections.abc import Generator
from contextlib import suppress
from pathlib import Path
from unittest.mock import patch

import pytest
from fidp_api.db.base import Base
from fidp_api.db.models import ArtifactRow, DocumentRow, RunRow
from fidp_api.pipeline.runner import PipelineRunner
from fidp_api.providers import FakeProvider, OpenAICompatibleAdapter
from fidp_api.providers.base import ProviderCallError, ProviderRegistry
from fidp_api.storage import LocalStorage
from fidp_contracts.artifacts import ArtifactKind
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.documents import DocumentStatus
from fidp_contracts.llm import LlmRequest
from fidp_contracts.pipeline.kinds import NodeStatus
from fidp_contracts.pipeline.runs import RunConfigSnapshot
from fidp_contracts.pipeline.state import PipelineState
from fidp_contracts.settings import HitlPolicy, LlmProvider, LlmSelection, PrivacyPolicy
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

FORBIDDEN_HOSTS = {
    "api.openai.com",
    "api.anthropic.com",
    "generativelanguage.googleapis.com",
    "api.mistral.ai",
    "api.cohere.ai",
    "openrouter.ai",
}


@pytest.fixture
def socket_monitor() -> "Generator[list[tuple[str, int]], None, None]":
    """Intercept socket connections to verify zero outbound third-party calls."""
    outbound_calls: list[tuple[str, int]] = []
    original_connect = socket.socket.connect

    def guarded_connect(self, address):
        host, port = address[0], address[1]
        outbound_calls.append((host, port))
        if any(forbidden in str(host) for forbidden in FORBIDDEN_HOSTS):
            raise AssertionError(
                f"AIR-GAP VIOLATION: Unauthorized outbound connection to {host}:{port}"
            )
        return original_connect(self, address)

    with patch.object(socket.socket, "connect", guarded_connect):
        yield outbound_calls


def _create_minimal_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.drawString(100, 700, "Acme Solutions Ltd - Invoice INV-2026-001")
    c.drawString(100, 680, "Subtotal: $100.00")
    c.drawString(100, 660, "Total: $100.00")
    c.save()
    return buf.getvalue()


def test_airgap_local_provider_isolation(tmp_path: Path, socket_monitor) -> None:
    """Verify that running extraction with local provider makes zero external connections."""
    db_file = tmp_path / "airgap_test.db"
    engine = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()

    storage = LocalStorage(tmp_path / "artifacts")
    registry = ProviderRegistry()
    registry.register(
        FakeProvider(
            default_payload={
                "vendor_name": "Local Sovereign Vendor",
                "invoice_number": "INV-LOCAL-001",
                "subtotal": "100.00",
                "total": "100.00",
                "line_items": [
                    {
                        "description": "On-Premises Compute Service",
                        "quantity": "1",
                        "unit_price": "100.00",
                        "amount": "100.00",
                    }
                ],
            },
            provider=LlmProvider.OPENAI_COMPATIBLE,
        )
    )

    run_id = new_id("run")
    doc_id = new_id("doc")
    art_id = new_id("art")
    user_id = "usr_airgap"
    now = utcnow()

    # Configure local on-premise model selection
    config = RunConfigSnapshot(
        document_type=DocumentType.INVOICE,
        schema_version="1.0",
        pipeline_id="invoice.default",
        llm=LlmSelection(
            provider=LlmProvider.OPENAI_COMPATIBLE,
            model="llama3.2:latest",
            base_url="http://127.0.0.1:11434/v1",
        ),
        hitl=HitlPolicy(),
        privacy=PrivacyPolicy(),
    )

    # Seed minimal valid PDF artifact and persist metadata
    pdf_bytes = _create_minimal_pdf()
    uri = storage.put(user_id, pdf_bytes, "pdf")
    sha = hashlib.sha256(pdf_bytes).hexdigest()

    session.add(
        ArtifactRow(
            artifact_id=art_id,
            document_id=doc_id,
            run_id=run_id,
            kind=ArtifactKind.SOURCE_PDF.value,
            storage_uri=uri,
            sha256=sha,
            size_bytes=len(pdf_bytes),
            content_type="application/pdf",
            created_at=now,
            meta={},
        )
    )
    session.add(
        DocumentRow(
            document_id=doc_id,
            user_id=user_id,
            filename="invoice.pdf",
            size_bytes=len(pdf_bytes),
            sha256=sha,
            source_artifact_id=art_id,
            status=DocumentStatus.QUEUED.value,
            uploaded_at=now,
            updated_at=now,
        )
    )
    session.add(
        RunRow(
            run_id=run_id,
            document_id=doc_id,
            config=config.model_dump(mode="json"),
            status=NodeStatus.PENDING.value,
            started_at=now,
            triggered_by=user_id,
        )
    )
    session.commit()

    initial_state = PipelineState(
        run_id=run_id,
        document_id=doc_id,
        user_id=user_id,
        config=config,
        source_artifact_id=art_id,
    )

    runner = PipelineRunner()
    final_state = runner.run(
        state=initial_state,
        session=session,
        storage=storage,
        providers=registry,
    )

    # Assertions: zero pipeline errors and zero forbidden socket connections
    assert final_state.error is None
    for host, port in socket_monitor:
        assert host not in FORBIDDEN_HOSTS, f"Leaked outbound connection to {host}:{port}"

    session.close()


def test_openai_compatible_adapter_blocks_third_party(socket_monitor):
    """Verify OpenAICompatibleAdapter addresses only the configured local base_url."""
    adapter = OpenAICompatibleAdapter(timeout_s=1.0)
    selection = LlmSelection(
        provider=LlmProvider.OPENAI_COMPATIBLE,
        model="llama3.2",
        base_url="http://127.0.0.1:11434/v1",
    )
    request = LlmRequest(model="llama3.2", prompt="extract")

    # Attempt request against local port; catch expected connection failure
    with suppress(ProviderCallError):
        adapter.complete(request, selection, api_key=None)

    # Verify no socket calls ever went to external provider hosts
    for host, port in socket_monitor:
        assert host not in FORBIDDEN_HOSTS, f"Forbidden outbound attempt to {host}:{port}"
