# apps/api/tests/test_airgap.py
"""Test air-gap enforcement: verify zero outbound network calls to third-party AI providers."""

import socket
from pathlib import Path
from unittest.mock import patch

import pytest
from fidp_api.db.base import Base
from fidp_api.pipeline.runner import PipelineRunner
from fidp_api.providers import FakeProvider
from fidp_api.providers.base import ProviderRegistry
from fidp_api.storage import LocalStorage
from fidp_contracts.common import new_id
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.pipeline.runs import RunConfigSnapshot
from fidp_contracts.pipeline.state import PipelineState
from fidp_contracts.settings import HitlPolicy, LlmProvider, LlmSelection
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

FORBIDDEN_HOSTS = {
    "api.openai.com",
    "api.anthropic.com",
    "generativelanguage.googleapis.com",
    "api.mistral.ai",
    "api.cohere.ai",
}


@pytest.fixture
def socket_monitor():
    """Intercept socket connections to verify zero outbound third-party calls."""
    outbound_calls: list[tuple[str, int]] = []
    original_connect = socket.socket.connect

    def guarded_connect(self, address):
        host, port = address[0], address[1]
        outbound_calls.append((host, port))
        if any(forbidden in host for forbidden in FORBIDDEN_HOSTS):
            raise AssertionError(
                f"AIR-GAP VIOLATION: Unauthorized outbound connection to {host}:{port}"
            )
        return original_connect(self, address)

    with patch.object(socket.socket, "connect", guarded_connect):
        yield outbound_calls


def test_airgap_local_provider_isolation(tmp_path: Path, socket_monitor):
    """Verify that running extraction with local provider makes zero external connections."""
    db_file = tmp_path / "airgap_test.db"
    engine = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()

    storage = LocalStorage(tmp_path / "artifacts")
    registry = ProviderRegistry()
    registry.register(FakeProvider(default_payload={"vendor_name": "Local Vendor"}))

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
    )

    # Seed minimal PDF artifact
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    uri = storage.put("usr_airgap", pdf_bytes, "pdf")

    initial_state = PipelineState(
        run_id=new_id("run"),
        document_id=new_id("doc"),
        user_id="usr_airgap",
        config=config,
        source_artifact_id="art_mock_source",
    )

    # Execute full pipeline through the runner
    runner = PipelineRunner()
    final_state = runner.run(
        state=initial_state,
        session=session,
        storage=storage,
        providers=registry,
    )

    # Assertions
    assert final_state.error is None
    for host, port in socket_monitor:
        assert host not in FORBIDDEN_HOSTS, f"Leaked outbound connection to {host}:{port}"

    session.close()
