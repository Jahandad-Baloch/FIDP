# FILE: apps/api/tests/test_pipeline.py

import hashlib
from pathlib import Path

import pytest
from fidp_api.db.base import Base
from fidp_api.db.models import ArtifactRow, DocumentRow, RunRow, UserRow
from fidp_api.pipeline.runner import PipelineRunner
from fidp_api.providers import FakeProvider
from fidp_api.providers.base import ProviderRegistry
from fidp_api.storage import LocalStorage
from fidp_contracts.artifacts import ArtifactKind
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.documents import DocumentStatus
from fidp_contracts.pipeline.runs import RunConfigSnapshot
from fidp_contracts.pipeline.state import PipelineState
from fidp_contracts.settings import HitlPolicy, LlmProvider, LlmSelection, PrivacyPolicy
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

FIXTURE_PDF = Path("packages/core/tests/fixtures/synthetic_statement.pdf")


@pytest.fixture
def test_env(tmp_path: Path):
    db_file = tmp_path / "test_pipeline.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()

    storage = LocalStorage(tmp_path / "artifacts")
    providers = ProviderRegistry()
    providers.register(FakeProvider())

    # Create user
    user = UserRow(user_id="usr_test_1", display_name="Test User", created_at=utcnow())
    session.add(user)

    # Seed source artifact & document
    pdf_bytes = FIXTURE_PDF.read_bytes() if FIXTURE_PDF.exists() else b"%PDF-1.4 mock content"
    sha = hashlib.sha256(pdf_bytes).hexdigest()
    uri = storage.put("usr_test_1", pdf_bytes, "pdf")

    doc_id = new_id("doc")
    art_id = new_id("art")

    artifact = ArtifactRow(
        artifact_id=art_id,
        document_id=doc_id,
        kind=ArtifactKind.SOURCE_PDF.value,
        storage_uri=uri,
        sha256=sha,
        size_bytes=len(pdf_bytes),
        content_type="application/pdf",
        created_at=utcnow(),
        meta={},
    )
    doc = DocumentRow(
        document_id=doc_id,
        user_id="usr_test_1",
        filename="scotiabank.pdf",
        size_bytes=len(pdf_bytes),
        sha256=sha,
        source_artifact_id=art_id,
        status=DocumentStatus.QUEUED.value,
        uploaded_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(artifact)
    session.add(doc)
    session.commit()

    yield session, storage, providers, doc_id, art_id
    session.close()


def test_pipeline_runner_end_to_end_to_needs_review(test_env):
    session, storage, providers, doc_id, art_id = test_env
    run_id = new_id("run")

    config = RunConfigSnapshot(
        document_type=DocumentType.BANK_STATEMENT,
        schema_version="1.0",
        pipeline_id="bank_statement.default",
        llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-6-luna"),
        hitl=HitlPolicy(auto_approve_when_clean=False),
        privacy=PrivacyPolicy(mask_account_holder=True),
    )

    # Seed the RunRow so audit_node can create RunNodeRow without violating foreign key
    run_row = RunRow(
        run_id=run_id,
        document_id=doc_id,
        config=config.model_dump(mode="json"),
        status="pending",
        started_at=utcnow(),
        triggered_by="system",
    )
    session.add(run_row)
    session.commit()

    initial_state = PipelineState(
        run_id=run_id,
        document_id=doc_id,
        user_id="usr_test_1",
        config=config,
        source_artifact_id=art_id,
    )

    runner = PipelineRunner()
    final_state = runner.run(
        state=initial_state,
        session=session,
        storage=storage,
        providers=providers,
    )

    assert final_state.error is None
    assert final_state.geometry is not None
    assert final_state.classify is not None
    assert final_state.extract is not None
    assert final_state.align is not None
    assert final_state.validate_ is not None

    assert final_state.hitl is not None
    assert final_state.hitl.run_id == run_id

    doc_row = (
        session.execute(select(DocumentRow).where(DocumentRow.document_id == doc_id))
        .scalars()
        .one()
    )
    assert doc_row.status == DocumentStatus.NEEDS_REVIEW.value
    assert doc_row.current_result_id is not None
    assert doc_row.current_result_version == 1
