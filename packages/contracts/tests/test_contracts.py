import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fidp_contracts.catalog import PipelineDefinition, PipelineEdge, PipelineNodeDef
from fidp_contracts.common import JsonPointer, Rect, new_node_id, pointer_matches
from fidp_contracts.doctypes.bank_statement import (
    BankStatementExtraction,
    BankStatementResult,
    Transaction,
)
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
from fidp_contracts.provenance import Link, LinkStatus, ProvenanceMap, Span
from fidp_contracts.results import DocumentInfo, FieldMeta
from fidp_contracts.settings import LlmProvider, ProviderCredentialCreate, ProviderCredentialView
from pydantic import TypeAdapter, ValidationError

NOW = datetime(2026, 10, 15, tzinfo=UTC)
FIX = Path(__file__).parent / "fixtures"


def make_result(**over):
    n1, n2 = new_node_id(), new_node_id()
    span = Span(page=1, word_ids=["p1w1"], rects=[(10, 10, 50, 20)])
    base = dict(
        result_id="r1",
        document_id="d1",
        run_id="run1",
        version=1,
        schema_version="1.0",
        created_at=NOW,
        created_by="system",
        document_info=DocumentInfo(page_count=2, currency="CAD"),
        extraction=BankStatementExtraction(
            transactions=[
                Transaction(
                    date=date(2023, 4, 24),
                    description="MB-Transfer",
                    withdrawal=Decimal("344.22"),
                    balance=Decimal("2276.12"),
                )
            ]
        ),
        node_ids={"/transactions/0/withdrawal": n1, "/transactions/0/balance": n2},
        field_meta={
            "/transactions/0/withdrawal": FieldMeta(node_id=n1, confidence=0.6),
            "/transactions/0/balance": FieldMeta(node_id=n2, confidence=0.99),
        },
        provenance=ProvenanceMap(
            links={
                "/transactions/0/withdrawal": Link(
                    node_id=n1, status=LinkStatus.EXACT, confidence=0.98, spans=[span]
                ),
                "/transactions/0/balance": Link(node_id=n2, status=LinkStatus.UNLINKED),
            }
        ),
    )
    base.update(over)
    return BankStatementResult(**base), n1, n2


# ---- primitives -------------------------------------------------------------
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


# ---- result envelope --------------------------------------------------------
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
    res, n1, _ = make_result()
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


# ---- settings / HITL / review ----------------------------------------------
def test_hitl_thresholds_and_review_items():
    res, n1, n2 = make_result(
        validation=ValidationReport(
            checks=[
                ValidationCheck(
                    id="balance_chain",
                    status=CheckStatus.FAILED,
                    message="mismatch",
                    pointers=["/transactions/0/balance"],
                )
            ]
        )
    )
    policy = HitlPolicy(
        confidence_threshold=0.85, per_field_thresholds={"/transactions/*/balance": 0.995}
    )
    assert policy.threshold_for("/transactions/3/balance") == 0.995
    assert policy.threshold_for("/transactions/3/withdrawal") == 0.85

    items = {i.pointer: i for i in compute_review_items(res, policy)}
    assert ReviewReason.LOW_CONFIDENCE in items["/transactions/0/withdrawal"].reasons
    assert {ReviewReason.UNLINKED, ReviewReason.FAILED_CHECK, ReviewReason.LOW_CONFIDENCE} <= set(
        items["/transactions/0/balance"].reasons
    )
    s = summarize(list(items.values()))
    assert (s.pending, s.unlinked, s.failed_checks, s.low_confidence) == (2, 1, 1, 2)

    # confirming a field removes it; raising tolerance changes the queue instantly
    res.field_meta["/transactions/0/balance"].review_state = ReviewState.CONFIRMED
    assert [
        i.pointer for i in compute_review_items(res, HitlPolicy(confidence_threshold=0.5))
    ] == []


def test_secret_never_serialized():
    c = ProviderCredentialCreate(provider=LlmProvider.OPENAI, label="k", api_key="sk-secret")
    assert "sk-secret" not in c.model_dump_json()
    assert "last4" in ProviderCredentialView.model_fields


# ---- queue / pipeline -------------------------------------------------------
def test_status_transitions():
    assert can_transition(DocumentStatus.PROCESSING, DocumentStatus.NEEDS_REVIEW)
    assert not can_transition(DocumentStatus.UPLOADED, DocumentStatus.APPROVED)
    assert all(s in ALLOWED_TRANSITIONS for s in DocumentStatus)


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


# ---- layout adapter (real output of geometry_index.py) ----------------------
def test_layout_adapter_on_geometry_index_output():
    d = json.loads((FIX / "synthetic_index.json").read_text())
    ix = layout_from_geometry_dict(d)
    assert len(ix.pages) == 2 and len(ix.tables) == 1
    t = ix.tables[0]
    assert len(t.rows) == 24 and t.pages == [1, 2]
    assert [c.role for c in t.columns] == ["date", "desc", "withdrawn", "deposited", "balance"]
    assert any(k.label_norm.startswith("minus total withdrawals") for k in ix.key_values)
    # lossless round trip through JSON
    assert LayoutIndex.model_validate_json(ix.model_dump_json()) == ix
    # every referenced word id exists
    ids = {w.id for w in ix.words}
    assert all(wid in ids for r in t.rows for c in r.cells.values() for wid in c.word_ids)
