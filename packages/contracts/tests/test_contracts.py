# FILE: packages/contracts/tests/test_contracts.py
import json

import pytest
from fidp_contracts.catalog import PipelineDefinition, PipelineEdge, PipelineNodeDef
from fidp_contracts.common import JsonPointer, Rect, new_node_id, pointer_matches
from fidp_contracts.doctypes.bank_statement import BankStatementExtraction, BankStatementResult
from fidp_contracts.doctypes.invoice import InvoiceExtraction, InvoiceResult
from fidp_contracts.doctypes.registry import AnyResult
from fidp_contracts.documents import (
    ALLOWED_TRANSITIONS,
    DetectedType,
    DocumentRecord,
    DocumentStatus,
    can_transition,
)
from fidp_contracts.pipeline.kinds import NodeKind, NodeStatus
from fidp_contracts.pipeline.runs import NodeEvent, PipelineEvent
from fidp_contracts.provenance import Link, LinkStatus, Span
from fidp_contracts.results import DocumentInfo, FieldMeta
from fidp_contracts.settings import (
    HitlPolicy,
    LlmProvider,
    ProviderCredentialCreate,
    ProviderCredentialView,
)
from fidp_contracts.testing import NOW, make_result
from pydantic import TypeAdapter, ValidationError


# ---- primitives -
def test_json_pointer_and_rect_and_confidence():
    ta = TypeAdapter(JsonPointer)
    assert ta.validate_python("") == "" and ta.validate_python("/a/0/b~1c")
    with pytest.raises(ValidationError):
        ta.validate_python("a/b")
    with pytest.raises(ValidationError):
        TypeAdapter(Rect).validate_python([50, 0, 10, 5])
    with pytest.raises(ValidationError):
        FieldMeta(node_id=new_node_id(), confidence=1.2)


def test_pointer_patterns():
    assert pointer_matches("/transactions/*/withdrawal", "/transactions/12/withdrawal")
    assert not pointer_matches("/transactions/*/withdrawal", "/transactions/12/deposit")


def test_extra_keys_forbidden():
    with pytest.raises(ValidationError):
        BankStatementExtraction(unknown_field=1)


# ---- result envelope -
def test_roundtrip_and_discriminated_union():
    res, *_ = make_result()
    raw = res.model_dump_json()
    assert isinstance(TypeAdapter(AnyResult).validate_json(raw), BankStatementResult)
    inv = InvoiceResult(
        result_id="r2",
        document_id="d2",
        run_id="x",
        version=1,
        schema_version="1.0",
        created_at=NOW,
        created_by="u1",
        document_info=DocumentInfo(),
        extraction=InvoiceExtraction(invoice_number="INV-1"),
    )
    assert isinstance(
        TypeAdapter(AnyResult).validate_python(json.loads(inv.model_dump_json())), InvoiceResult
    )


def test_wrong_document_type_rejected():
    res, *_ = make_result()
    d = json.loads(res.model_dump_json())
    d["document_type"] = "receipt"
    with pytest.raises(ValidationError):
        TypeAdapter(AnyResult).validate_python(d)


def test_node_id_consistency_enforced():
    _res, _n1, _n2 = make_result()
    with pytest.raises(ValidationError):
        make_result(field_meta={"/transactions/0/withdrawal": FieldMeta(node_id=new_node_id())})


def test_link_status_rules():
    nid = new_node_id()
    with pytest.raises(ValidationError):
        Link(node_id=nid, status=LinkStatus.EXACT)  # needs spans
    with pytest.raises(ValidationError):
        Link(
            node_id=nid,
            status=LinkStatus.UNLINKED,
            spans=[Span(page=1, word_ids=["a"], rects=[(0, 0, 1, 1)])],
        )  # must be empty
    with pytest.raises(ValidationError):
        Link(node_id=nid, status=LinkStatus.AMBIGUOUS)  # needs candidates


def test_provenance_stats():
    res, *_ = make_result()
    res.provenance.recompute_stats()
    assert res.provenance.stats.total == 2
    assert res.provenance.stats.by_status == {"exact": 1, "unlinked": 1}


# ---- settings / HITL -
def test_hitl_thresholds():
    policy = HitlPolicy(
        confidence_threshold=0.85, per_field_thresholds={"/transactions/*/balance": 0.995}
    )
    assert policy.threshold_for("/transactions/3/balance") == 0.995
    assert policy.threshold_for("/transactions/3/withdrawal") == 0.85
    assert policy.is_always_review("/x") is False


def test_secret_never_serialized():
    c = ProviderCredentialCreate(provider=LlmProvider.OPENAI, label="k", api_key="sk-secret")
    assert "sk-secret" not in c.model_dump_json()
    assert "last4" in ProviderCredentialView.model_fields


# ---- queue / pipeline
def test_status_transitions():
    assert can_transition(DocumentStatus.PROCESSING, DocumentStatus.NEEDS_REVIEW)
    assert not can_transition(DocumentStatus.UPLOADED, DocumentStatus.APPROVED)
    assert all(s in ALLOWED_TRANSITIONS for s in DocumentStatus)
    # Assert self-transitions are valid operational updates (Phase B fix)
    assert can_transition(DocumentStatus.APPROVED, DocumentStatus.APPROVED)
    assert can_transition(DocumentStatus.IN_REVIEW, DocumentStatus.IN_REVIEW)
    assert can_transition(DocumentStatus.NEEDS_REVIEW, DocumentStatus.NEEDS_REVIEW)


def test_effective_type():
    rec = dict(
        document_id="d",
        user_id="u",
        filename="a.pdf",
        size_bytes=1,
        sha256="x",
        uploaded_at=NOW,
        updated_at=NOW,
    )
    assert DocumentRecord(**rec).effective_type is None
    assert (
        DocumentRecord(
            **rec, detected_type=DetectedType(type="invoice", confidence=0.9)
        ).effective_type
        == "invoice"
    )
    assert DocumentRecord(**rec, requested_type="bank_statement").effective_type == "bank_statement"


def test_pipeline_definition_integrity():
    nodes = [
        PipelineNodeDef(node_id="a", kind=NodeKind.INGEST, label="Ingest"),
        PipelineNodeDef(node_id="b", kind=NodeKind.EXTRACT, label="Extract"),
    ]
    PipelineDefinition(
        id="p", document_type="any", nodes=nodes, edges=[PipelineEdge(source="a", target="b")]
    )
    with pytest.raises(ValidationError):
        PipelineDefinition(
            id="p", document_type="any", nodes=nodes, edges=[PipelineEdge(source="a", target="zz")]
        )


def test_pipeline_event_union():
    ev = TypeAdapter(PipelineEvent).validate_python(
        {
            "type": "node_update",
            "run_id": "r",
            "document_id": "d",
            "node": {"node_id": "n", "kind": "extract", "status": "running"},
        }
    )
    assert isinstance(ev, NodeEvent) and ev.node.status == NodeStatus.RUNNING
