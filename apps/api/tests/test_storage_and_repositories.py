# File: apps/api/tests/test_storage_and_repositories.py
import hashlib
from decimal import Decimal
from pathlib import Path

import pytest
from fidp_api.db.base import Base
from fidp_api.db.models import UserRow
from fidp_api.db.repositories import ArtifactRepository, DocumentRepository, ResultRepository
from fidp_api.storage import LocalStorage
from fidp_contracts.artifacts import Artifact, ArtifactKind
from fidp_contracts.common import new_id, new_node_id, utcnow
from fidp_contracts.doctypes.bank_statement import BankStatementExtraction, BankStatementResult
from fidp_contracts.documents import DocumentRecord, DocumentStatus
from fidp_contracts.provenance import Link, LinkStatus, ProvenanceMap
from fidp_contracts.results import DocumentInfo, FieldMeta
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker


@pytest.fixture
def db_session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path}/test.db")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()

    # Seed test users
    session.add(UserRow(user_id="usr_tenant_a", display_name="Tenant A", created_at=utcnow()))
    session.add(UserRow(user_id="usr_tenant_b", display_name="Tenant B", created_at=utcnow()))
    session.commit()

    yield session
    session.close()


def test_local_storage_roundtrip(tmp_path: Path):
    storage = LocalStorage(base_dir=tmp_path / "artifacts")
    dummy_pdf_bytes = b"%PDF-1.4 header and mock stream content"
    sha = hashlib.sha256(dummy_pdf_bytes).hexdigest()

    uri = storage.put(user_id="usr_tenant_a", content=dummy_pdf_bytes, ext="pdf")
    assert uri.startswith("file://")
    assert sha in uri
    assert f"usr_tenant_a/{sha[:2]}/{sha}.pdf" in uri

    read_back = storage.get(uri)
    assert read_back == dummy_pdf_bytes
    assert hashlib.sha256(read_back).hexdigest() == sha

    storage.delete(uri)
    with pytest.raises(FileNotFoundError):
        storage.get(uri)


def test_local_storage_path_traversal_guard(tmp_path: Path):
    storage = LocalStorage(base_dir=tmp_path / "artifacts")
    with pytest.raises(ValueError, match="Path traversal detected"):
        storage.get("file:///etc/passwd")


def test_document_and_artifact_repository(db_session: Session, tmp_path: Path):
    storage = LocalStorage(base_dir=tmp_path / "artifacts")
    doc_repo = DocumentRepository(db_session)
    art_repo = ArtifactRepository(db_session)

    pdf_content = b"%PDF-1.4 test bytes"
    sha = hashlib.sha256(pdf_content).hexdigest()
    uri = storage.put("usr_tenant_a", pdf_content, "pdf")

    doc_id = new_id("doc")
    doc = DocumentRecord(
        document_id=doc_id,
        user_id="usr_tenant_a",
        filename="bank_statement.pdf",
        size_bytes=len(pdf_content),
        sha256=sha,
        uploaded_at=utcnow(),
        updated_at=utcnow(),
    )
    doc_repo.create(doc)

    artifact = Artifact(
        artifact_id=new_id("art"),
        document_id=doc_id,
        kind=ArtifactKind.SOURCE_PDF,
        storage_uri=uri,
        sha256=sha,
        size_bytes=len(pdf_content),
        content_type="application/pdf",
        created_at=utcnow(),
    )
    art_repo.create_artifact("usr_tenant_a", artifact)
    db_session.commit()

    # Multi-tenant isolation verification
    assert doc_repo.get_by_id("usr_tenant_a", doc_id) is not None
    assert doc_repo.get_by_id("usr_tenant_b", doc_id) is None
    assert art_repo.get_artifact("usr_tenant_b", artifact.artifact_id) is None

    # Status transition verification
    doc_repo.update_status("usr_tenant_a", doc_id, DocumentStatus.QUEUED)
    db_session.commit()
    updated = doc_repo.get_by_id("usr_tenant_a", doc_id)
    assert updated is not None
    assert updated.status == DocumentStatus.QUEUED

    # Invalid status transition check
    with pytest.raises(ValueError, match="Illegal document status transition"):
        doc_repo.update_status("usr_tenant_a", doc_id, DocumentStatus.APPROVED)


def test_result_repository_versioning(db_session: Session):
    doc_repo = DocumentRepository(db_session)
    res_repo = ResultRepository(db_session)

    doc_id = new_id("doc")
    doc_repo.create(
        DocumentRecord(
            document_id=doc_id,
            user_id="usr_tenant_a",
            filename="statement.pdf",
            size_bytes=1024,
            sha256="abc123",
            uploaded_at=utcnow(),
            updated_at=utcnow(),
        )
    )

    node_id = new_node_id()
    result = BankStatementResult(
        result_id=new_id("res"),
        document_id=doc_id,
        run_id=new_id("run"),
        version=1,
        schema_version="1.0",
        created_at=utcnow(),
        created_by="system",
        document_info=DocumentInfo(issuer="Scotia", currency="CAD"),
        extraction=BankStatementExtraction(opening_balance=Decimal("1500.00")),
        node_ids={"/opening_balance": node_id},
        field_meta={"/opening_balance": FieldMeta(node_id=node_id, confidence=0.98)},
        provenance=ProvenanceMap(
            links={
                "/opening_balance": Link(
                    node_id=node_id,
                    status=LinkStatus.DERIVED,
                    method="derived",
                )
            }
        ),
    )

    saved = res_repo.create_version("usr_tenant_a", result)
    doc_repo.update_status(
        "usr_tenant_a",
        doc_id,
        DocumentStatus.QUEUED,
        result_id=saved.result_id,
        result_version=1,
    )
    db_session.commit()

    retrieved = res_repo.get_current("usr_tenant_a", doc_id)
    assert retrieved is not None
    assert retrieved.result_id == result.result_id
