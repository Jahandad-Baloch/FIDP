# FILE: apps/api/tests/test_m3_e2e.py
"""Milestone 3 Exit Verification: End-to-End Async Pipeline Gate Test."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fidp_api.db import queue
from fidp_api.db.base import Base
from fidp_api.db.models import UserRow
from fidp_api.dependencies import get_db, get_storage
from fidp_api.main import app
from fidp_api.providers import FakeProvider
from fidp_api.settings import get_settings
from fidp_api.storage import LocalStorage
from fidp_api.worker import dispatch_job, get_worker_registry
from fidp_contracts.common import utcnow
from fidp_contracts.pipeline.jobs import ProcessDocumentJob
from fidp_contracts.results import ValidationReport
from fidp_contracts.settings import LlmProvider
from fidp_eval.synthetic.statement import expected_extraction
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

FIXTURE_PDF = Path("packages/core/tests/fixtures/synthetic_statement.pdf")


@pytest.fixture(scope="module")
def test_storage(tmp_path_factory):
    storage_dir = tmp_path_factory.mktemp("test_artifacts")
    return LocalStorage(storage_dir)


@pytest.fixture(scope="module")
def test_db_engine(tmp_path_factory):
    """Connects to local PostgreSQL if available, otherwise spins up an isolated SQLite test DB."""
    settings = get_settings()
    url = settings.database_url
    if "@postgres:" in url:
        url = url.replace("@postgres:", "@localhost:")

    try:
        engine = create_engine(url, pool_pre_ping=True)
        with engine.connect():
            pass
        return engine
    except Exception:
        db_path = tmp_path_factory.mktemp("db") / "test_m3.db"
        return create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
        )


@pytest.fixture(scope="module", autouse=True)
def setup_db(test_db_engine, test_storage):
    test_session_factory = sessionmaker(autocommit=False, autoflush=False, bind=test_db_engine)

    app.dependency_overrides[get_storage] = lambda: test_storage

    def override_get_db():
        session = test_session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db

    # Clean stale tables from previous test runs, then initialize schema with fence_token column
    Base.metadata.drop_all(bind=test_db_engine)
    Base.metadata.create_all(bind=test_db_engine)

    with test_session_factory() as session:
        user = session.get(UserRow, "usr_admin_default")
        if not user:
            session.add(
                UserRow(
                    user_id="usr_admin_default",
                    display_name="Admin",
                    created_at=utcnow(),
                )
            )
            session.commit()

    yield test_session_factory

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=test_db_engine)


@pytest.fixture
def client():
    return TestClient(app)


def test_upload_to_needs_review_pipeline(client, setup_db, test_storage):
    """M3 Exit Gate: PDF intake -> Queue -> LangGraph -> needs_review status with >=95% provenance."""
    test_session_factory = setup_db
    assert FIXTURE_PDF.exists(), f"Fixture PDF missing at {FIXTURE_PDF.resolve()}"
    pdf_bytes = FIXTURE_PDF.read_bytes()

    # Configure the test worker's FakeProvider to return the extraction matching the synthetic PDF
    registry = get_worker_registry()
    registry._adapters[LlmProvider.OPENAI] = FakeProvider(default_payload=expected_extraction())

    # 1. Upload Document
    resp = client.post(
        "/api/v1/documents",
        files={"file": ("synthetic_statement.pdf", pdf_bytes, "application/pdf")},
        data={"requested_type": "bank_statement", "priority": 10},
    )
    assert resp.status_code == 201, resp.text
    doc_id = resp.json()["document_id"]

    # 2. Worker step: claim from queue and run graph
    with test_session_factory() as session:
        job = queue.claim(session, worker_id="test_worker_1")
        session.commit()
        assert job is not None
        assert isinstance(job.payload, ProcessDocumentJob)
        assert job.payload.document_id == doc_id

    # Execute worker processing
    dispatch_job(test_session_factory, job, "test_worker_1", storage=test_storage)

    # 3. Assert M3 exit state on the document record
    doc_detail_resp = client.get(f"/api/v1/documents/{doc_id}")
    assert doc_detail_resp.status_code == 200
    doc_data = doc_detail_resp.json()

    assert doc_data["record"]["status"] == "needs_review", (
        f"Pipeline ended in unexpected status: {doc_data['record']['status']}"
    )

    # 4. Verify extraction, arithmetic checks, and provenance coverage
    res_resp = client.get(f"/api/v1/documents/{doc_id}/result")
    assert res_resp.status_code == 200
    result = res_resp.json()

    assert result["document_type"] == "bank_statement"
    assert len(result["extraction"]["transactions"]) > 0

    # Clean verification via contract model:
    validation_report = ValidationReport.model_validate(result["validation"])
    assert validation_report.passed is True

    # Provenance coverage check >= 95%
    links = result["provenance"]["links"]
    assert len(links) > 0, "No provenance links were generated"

    linked_count = sum(
        1
        for link_entry in links.values()
        if link_entry["status"] in ("exact", "fuzzy", "derived", "manual")
    )
    coverage = linked_count / len(links)
    assert coverage >= 0.95, f"Coverage {coverage:.2%} fell below the 95% M3 threshold"
