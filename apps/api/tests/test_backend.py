# FILE: apps/api/tests/test_backend.py
from datetime import UTC, date, datetime, timedelta

import pytest
from fidp_api.db import queue
from fidp_api.db.base import Base
from fidp_api.db.mapping import (
    corrections_to_rows,
    document_from_row,
    document_to_row,
    job_from_row,
    llm_call_from_row,
    llm_call_to_row,
    result_to_row,
    row_to_result,
)
from fidp_api.db.models import CorrectionRow, DocumentRow, JobRow, LlmCallRow, ResultRow
from fidp_api.db.usage import record_call, usage_summary
from fidp_api.security import CredentialVault, credential_view, generate_master_key
from fidp_contracts.alignment import AlignmentReport
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.documents import DetectedType, DocumentRecord, DocumentStatus, ReviewSummary
from fidp_contracts.errors import (
    ERROR_SPECS,
    PROVIDER_ERROR_CODE,
    ErrorCode,
    ProviderErrorKind,
    make_error,
)
from fidp_contracts.llm import LlmCallRecord, TokenUsage
from fidp_contracts.pipeline.jobs import (
    ExportJob,
    JobKind,
    JobStatus,
    ProcessDocumentJob,
    RetryPolicy,
)
from fidp_contracts.pipeline.runs import RunConfigSnapshot, SseEnvelope
from fidp_contracts.pipeline.state import (
    AlignOutput,
    ClassifyOutput,
    ExtractOutput,
    GeometryOutput,
    HitlAction,
    HitlDecision,
    HitlInterrupt,
    PipelineState,
    ValidateOutput,
)
from fidp_contracts.provenance import ProvenanceMap
from fidp_contracts.results import Correction, CorrectionOp, ValidationReport
from fidp_contracts.settings import (
    HitlPolicy,
    LlmProvider,
    LlmSelection,
    ProviderCredentialCreate,
)
from fidp_contracts.testing import make_result
from fidp_core.cost import compute_cost
from fidp_core.result_migrations import (
    MigrationError,
    _clear_for_tests,
    migrate_result,
    register_migration,
)
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

T0 = datetime(2026, 10, 17, 12, 0, tzinfo=UTC)


@pytest.fixture()
def s():
    eng = create_engine(
        "sqlite+pysqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(eng)
    with Session(eng) as session:
        yield session


def job_payload(n: int = 1) -> ProcessDocumentJob:
    return ProcessDocumentJob(
        document_id=f"doc_{n}",
        run_id=f"run_{n}",
        user_id="usr_test_1",
    )


def export_payload(n: int = 1) -> ExportJob:
    return ExportJob(
        document_id=f"doc_{n}",
        result_id=f"res_{n}",
        format="csv",
        user_id="usr_test_1",
    )


# ---- persistence round trips
def test_document_roundtrip(s):
    rec = DocumentRecord(
        document_id="d1",
        user_id="u1",
        filename="a.pdf",
        size_bytes=10,
        sha256="x" * 64,
        detected_type=DetectedType(type="invoice", confidence=0.9),
        status=DocumentStatus.NEEDS_REVIEW,
        review_summary=ReviewSummary(pending=3),
        uploaded_at=T0,
        updated_at=T0,
        error=make_error(ErrorCode.PDF_UNREADABLE),
        priority=2,
        batch_id="b1",
    )
    s.add(document_to_row(rec))
    s.commit()
    s.expire_all()
    assert document_from_row(s.get(DocumentRow, "d1")) == rec


def test_result_and_corrections_roundtrip_and_unique_version(s):
    res, n1, _ = make_result()
    res.corrections.append(
        Correction(
            id="c1",
            pointer="/transactions/0/withdrawal",
            node_id=n1,
            op=CorrectionOp.REPLACE,
            old="344.22",
            new={"v": 500},
            user_id="u1",
            at=T0,
            reason="typo",
        )
    )
    s.add(result_to_row(res))
    s.add_all(corrections_to_rows(res))
    s.commit()
    s.expire_all()
    rows = s.query(CorrectionRow).all()
    back = row_to_result(s.get(ResultRow, "r1"), rows)
    assert (
        back == res
        and back.extraction.transactions[0].withdrawal == res.extraction.transactions[0].withdrawal
    )
    dup = result_to_row(res)
    dup.result_id = "r1-dup"
    s.add(dup)
    with pytest.raises(IntegrityError):
        s.commit()


def test_job_and_llm_call_roundtrip(s):
    job = queue.enqueue(s, job_payload(), now=T0)
    s.commit()
    s.expire_all()
    assert job_from_row(s.get(JobRow, job.job_id)) == job
    call = LlmCallRecord(
        call_id="c1",
        user_id="u1",
        provider=LlmProvider.OPENAI,
        model="m",
        started_at=T0,
        usage=TokenUsage(input_tokens=10, output_tokens=5, cached_input_tokens=2),
        cost_usd=0.01,
        status="error",
        error=make_error(ErrorCode.PROVIDER_TIMEOUT),
    )
    s.add(llm_call_to_row(call))
    s.commit()
    s.expire_all()
    assert llm_call_from_row(s.get(LlmCallRow, "c1")) == call


# ---- queue tests ----
def test_idempotent_enqueue_and_priority_order(s):
    """Verifies:
    1. Idempotency key deduplication returns the existing job.
    2. Highest priority is claimed first.
    3. Equal priority claims follow strict FIFO (created_at.asc).
    """
    # 1. Enqueue 'a' at T0 (priority 0)
    a = queue.enqueue(s, job_payload(1), idempotency_key="doc1:run1", priority=0, now=T0)

    # Assert idempotency returns identical job_id without duplicate insert
    dup = queue.enqueue(s, job_payload(1), idempotency_key="doc1:run1", priority=0, now=T0)
    assert dup.job_id == a.job_id

    # 2. Enqueue 'low' with same priority (0) but 10ms later
    low = queue.enqueue(s, job_payload(2), priority=0, now=T0 + timedelta(milliseconds=10))

    # 3. Enqueue 'high' with priority 5 at T0 + 1s
    high = queue.enqueue(s, job_payload(3), priority=5, now=T0 + timedelta(seconds=1))

    # 4. Claim all runnable jobs at T0 + 5s
    claim_time = T0 + timedelta(seconds=5)
    claimed_first = queue.claim(s, "worker_1", now=claim_time)
    claimed_second = queue.claim(s, "worker_1", now=claim_time)
    claimed_third = queue.claim(s, "worker_1", now=claim_time)
    empty_claim = queue.claim(s, "worker_1", now=claim_time)

    assert claimed_first is not None and claimed_first.job_id == high.job_id  # Priority 5
    assert claimed_second is not None and claimed_second.job_id == a.job_id  # Priority 0, T0
    assert claimed_third is not None and claimed_third.job_id == low.job_id  # Priority 0, T0 + 10ms
    assert empty_claim is None


def test_claim_with_kinds_filter(s):
    """Workers restricted to specific JobKinds should only claim matching jobs."""
    doc_job = queue.enqueue(s, job_payload(10), now=T0)
    exp_job = queue.enqueue(s, export_payload(10), now=T0)

    # Claim only export jobs
    claimed_export = queue.claim(s, "worker_exporter", kinds=[JobKind.EXPORT], now=T0)
    assert claimed_export is not None
    assert claimed_export.job_id == exp_job.job_id
    assert claimed_export.kind == JobKind.EXPORT

    # ProcessDocument job remains queued
    claimed_doc = queue.claim(s, "worker_processor", kinds=[JobKind.PROCESS_DOCUMENT], now=T0)
    assert claimed_doc is not None
    assert claimed_doc.job_id == doc_job.job_id
    assert claimed_doc.kind == JobKind.PROCESS_DOCUMENT


def test_claim_heartbeat_and_complete_lifecycle(s):
    """Full successful job execution lifecycle: enqueue -> claim -> heartbeat -> complete."""
    job = queue.enqueue(s, job_payload(100), now=T0)
    assert job.status == JobStatus.QUEUED

    # Worker 1 claims job
    claimed = queue.claim(s, "w1", now=T0)
    assert claimed is not None
    assert claimed.status == JobStatus.RUNNING
    assert claimed.attempts == 1

    # Heartbeat from correct worker succeeds
    t1 = T0 + timedelta(seconds=10)
    assert queue.heartbeat(s, claimed.job_id, worker_id="w1", now=t1) is True

    # Heartbeat from wrong worker fails
    assert queue.heartbeat(s, claimed.job_id, worker_id="w2", now=t1) is False

    # Complete marks status SUCCEEDED and clears locks
    t2 = T0 + timedelta(seconds=20)
    finished = queue.complete(s, claimed.job_id, now=t2)
    assert finished.status == JobStatus.SUCCEEDED
    assert finished.locked_by is None
    assert finished.locked_at is None


def test_fail_exponential_backoff_and_exhaustion(s):
    """Retryable errors backoff exponentially; non-retryable or max attempts mark FAILED."""
    policy = RetryPolicy(max_attempts=3, base_delay_s=5.0, factor=2.0)
    job = queue.enqueue(s, job_payload(200), policy=policy, now=T0)

    # Attempt 1 fails with retryable error -> re-queues with 5s delay
    queue.claim(s, "w1", now=T0)
    err_retryable = make_error(ErrorCode.PROVIDER_RATE_LIMIT, "Rate limit hit")
    failed_1 = queue.fail(s, job.job_id, err_retryable, policy=policy, now=T0)
    assert failed_1.status == JobStatus.QUEUED
    assert failed_1.attempts == 1
    assert failed_1.run_after == T0 + timedelta(seconds=5.0)

    # Cannot claim before backoff expires
    assert queue.claim(s, "w1", now=T0 + timedelta(seconds=4.0)) is None

    # Attempt 2 at T0 + 5s fails -> backoff 10s (5 * 2^1)
    t_retry1 = T0 + timedelta(seconds=5.0)
    queue.claim(s, "w1", now=t_retry1)
    failed_2 = queue.fail(s, job.job_id, err_retryable, policy=policy, now=t_retry1)
    assert failed_2.status == JobStatus.QUEUED
    assert failed_2.attempts == 2
    assert failed_2.run_after == t_retry1 + timedelta(seconds=10.0)

    # Attempt 3 fails -> max attempts reached (3 >= 3) -> marked FAILED
    t_retry2 = t_retry1 + timedelta(seconds=10.0)
    queue.claim(s, "w1", now=t_retry2)
    failed_3 = queue.fail(s, job.job_id, err_retryable, policy=policy, now=t_retry2)
    assert failed_3.status == JobStatus.FAILED
    assert failed_3.attempts == 3


def test_reclaim_stale_abandoned_jobs(s):
    """Dead worker recovery: jobs locked beyond stale_after_s are reclaimed."""
    policy = RetryPolicy(stale_after_s=60.0, max_attempts=2)
    job = queue.enqueue(s, job_payload(300), policy=policy, now=T0)

    # Worker claims and crashes (no heartbeat)
    queue.claim(s, "crashed_worker", now=T0)

    # 59 seconds later: job is not yet stale
    assert queue.reclaim_stale(s, policy=policy, now=T0 + timedelta(seconds=59)) == 0

    # 61 seconds later: reaper reclaims job back to QUEUED
    reclaimed = queue.reclaim_stale(s, policy=policy, now=T0 + timedelta(seconds=61))
    assert reclaimed == 1

    # Second worker successfully picks up the job
    re_claimed = queue.claim(s, "worker_2", now=T0 + timedelta(seconds=62))
    assert re_claimed is not None
    assert re_claimed.job_id == job.job_id
    assert re_claimed.attempts == 2


def test_cancel_job(s):
    """Queued/running jobs can be cancelled; terminal jobs return False."""
    job = queue.enqueue(s, job_payload(400), now=T0)
    assert queue.cancel(s, job.job_id, now=T0) is True

    # Re-cancelling a cancelled job returns False
    assert queue.cancel(s, job.job_id, now=T0) is False

    # Cannot claim a cancelled job
    assert queue.claim(s, "w1", now=T0) is None


def test_future_jobs_wait_and_kind_filter(s):
    queue.enqueue(s, job_payload(1), run_after=T0 + timedelta(minutes=1), now=T0)
    assert queue.claim(s, "w", now=T0) is None
    assert queue.claim(s, "w", kinds=[JobKind.EXPORT], now=T0 + timedelta(minutes=2)) is None
    assert (
        queue.claim(s, "w", kinds=[JobKind.PROCESS_DOCUMENT], now=T0 + timedelta(minutes=2))
        is not None
    )


def test_retry_with_backoff_then_fail(s):
    j = queue.enqueue(s, job_payload(), now=T0)
    err = make_error(ErrorCode.PROVIDER_RATE_LIMIT)
    t = T0
    for attempt, delay in [(1, 5), (2, 10)]:
        claimed = queue.claim(s, "w", now=t)
        assert claimed.attempts == attempt
        after = queue.fail(s, j.job_id, err, now=t)
        assert after.status == JobStatus.QUEUED and after.run_after == t + timedelta(seconds=delay)
        assert queue.claim(s, "w", now=t + timedelta(seconds=delay - 1)) is None  # not yet
        t += timedelta(seconds=delay)
    queue.claim(s, "w", now=t)  # attempt 3 = max
    final = queue.fail(s, j.job_id, err, now=t)
    assert final.status == JobStatus.FAILED and final.last_error.code == "provider_rate_limit"


def test_non_retryable_fails_immediately_and_complete_cancel(s):
    a = queue.enqueue(s, job_payload(1), now=T0)
    queue.claim(s, "w", now=T0)
    assert (
        queue.fail(s, a.job_id, make_error(ErrorCode.PDF_ENCRYPTED), now=T0).status
        == JobStatus.FAILED
    )
    b = queue.enqueue(s, job_payload(2), now=T0)
    queue.claim(s, "w", now=T0)
    assert queue.complete(s, b.job_id, now=T0).status == JobStatus.SUCCEEDED
    c = queue.enqueue(s, job_payload(3), now=T0)
    assert queue.cancel(s, c.job_id, now=T0) is True and queue.cancel(s, b.job_id) is False
    assert queue.claim(s, "w", now=T0 + timedelta(hours=1)) is None


def test_stale_job_recovery_and_heartbeat(s):
    pol = RetryPolicy(stale_after_s=60)
    a = queue.enqueue(s, job_payload(1), now=T0)
    queue.claim(s, "w1", now=T0)
    b = queue.enqueue(s, job_payload(2), now=T0)
    queue.claim(s, "w2", now=T0)
    assert queue.heartbeat(s, b.job_id, "w2", now=T0 + timedelta(seconds=90)) is True
    assert queue.heartbeat(s, b.job_id, "someone-else") is False
    assert (
        queue.reclaim_stale(s, policy=pol, now=T0 + timedelta(seconds=100)) == 1
    )  # only the silent one
    again = queue.claim(s, "w3", now=T0 + timedelta(seconds=100))
    assert again.job_id == a.job_id and again.attempts == 2
    # exhausted attempts -> failed rather than looping forever
    row = s.get(JobRow, a.job_id)
    row.attempts = row.max_attempts
    assert queue.heartbeat(s, b.job_id, "w2", now=T0 + timedelta(seconds=480))  # b stays alive
    assert queue.reclaim_stale(s, policy=pol, now=T0 + timedelta(seconds=500)) == 1
    assert s.get(JobRow, a.job_id).status == "failed"


# ---- usage / vault
def test_usage_summary(s):
    def call(i, day, model, tin, tout, cost, status="success"):
        return LlmCallRecord(
            call_id=f"c{i}",
            user_id="u1",
            provider=LlmProvider.ANTHROPIC,
            model=model,
            status=status,
            usage=TokenUsage(input_tokens=tin, output_tokens=tout),
            cost_usd=cost,
            started_at=datetime(2026, 10, day, 9, tzinfo=UTC),
        )

    for c in [
        call(1, 15, "m1", 1000, 200, 0.01),
        call(2, 15, "m1", 500, 100, 0.005, "error"),
        call(3, 16, "m2", 100, 10, 0.001),
    ]:
        record_call(s, c)
    s.add(
        llm_call_to_row(
            LlmCallRecord(
                call_id="other",
                user_id="u2",
                provider=LlmProvider.OPENAI,
                model="m1",
                started_at=datetime(2026, 10, 15, tzinfo=UTC),
            )
        )
    )
    s.commit()
    u = usage_summary(s, "u1", date(2026, 10, 15), date(2026, 10, 16))
    assert (u.total_calls, u.total_tokens, u.total_cost_usd) == (3, 1910, 0.016)
    d15 = u.by_day_model[0]
    assert (d15.day, d15.model, d15.calls, d15.errors, d15.tokens_in) == (
        date(2026, 10, 15),
        "m1",
        2,
        1,
        1500,
    )
    assert usage_summary(s, "u1", date(2026, 10, 17), date(2026, 10, 18)).total_calls == 0


def test_credential_vault(s):
    v = CredentialVault(generate_master_key())
    row = v.new_row(
        "u1",
        ProviderCredentialCreate(
            provider=LlmProvider.OPENAI, label="main", api_key="sk-abcdef1234"
        ),
        T0,
    )
    s.add(row)
    s.commit()
    assert (
        "sk-abcdef1234" not in row.encrypted_key and v.decrypt(row.encrypted_key) == "sk-abcdef1234"
    )
    view = credential_view(row)
    assert view.last4 == "1234" and "sk-abcdef" not in view.model_dump_json()
    with pytest.raises(ValueError):
        CredentialVault(generate_master_key()).decrypt(row.encrypted_key)
    with pytest.raises(RuntimeError):
        CredentialVault(None)


# ---- taxonomy / HITL / state / SSE
def test_error_taxonomy_is_complete():
    assert set(ERROR_SPECS) == set(ErrorCode)
    assert (
        make_error(ErrorCode.PROVIDER_TIMEOUT).retryable
        and not make_error(ErrorCode.PROVIDER_AUTH).retryable
    )
    assert set(PROVIDER_ERROR_CODE) == set(ProviderErrorKind)
    p = RetryPolicy(base_delay_s=5, factor=2, max_delay_s=30)
    assert [p.delay_for(n) for n in (1, 2, 3, 4, 5)] == [5, 10, 20, 30, 30]


def test_hitl_decision_rules():
    HitlDecision(action=HitlAction.APPROVE, user_id="u")
    HitlDecision(action=HitlAction.EDIT_AND_APPROVE, user_id="u", result_version=3)
    llm = LlmSelection(provider=LlmProvider.OPENAI, model="m")
    HitlDecision(action=HitlAction.RERUN, user_id="u", rerun_llm=llm)
    for bad in [
        dict(action=HitlAction.EDIT_AND_APPROVE),
        dict(action=HitlAction.REJECT, comment=" "),
        dict(action=HitlAction.APPROVE, rerun_llm=llm),
    ]:
        with pytest.raises(ValidationError):
            HitlDecision(user_id="u", **bad)


def test_pipeline_state_roundtrip():
    llm = LlmSelection(provider=LlmProvider.ANTHROPIC, model="m")
    cfg = RunConfigSnapshot(
        document_type="bank_statement",
        schema_version="1.0",
        pipeline_id="p",
        llm=llm,
        hitl=HitlPolicy(),
    )
    call = LlmCallRecord(call_id="c", provider=LlmProvider.ANTHROPIC, model="m", started_at=T0)
    st = PipelineState(
        run_id="r",
        document_id="d",
        user_id="u",
        config=cfg,
        source_artifact_id="a1",
        classify=ClassifyOutput(detected=DetectedType(type="bank_statement", confidence=0.95)),
        geometry=GeometryOutput(
            layout_artifact_id="a2", page_count=2, word_count=300, table_rows=24
        ),
        extract=ExtractOutput(llm_call=call, extraction={"transactions": []}),
        align=AlignOutput(provenance=ProvenanceMap(), node_ids={}, report=AlignmentReport()),
        validate_=ValidateOutput(report=ValidationReport(), review_summary=ReviewSummary()),
        hitl=HitlInterrupt(
            run_id="r",
            document_id="d",
            result_id="res",
            version=1,
            review_summary=ReviewSummary(pending=2),
            created_at=T0,
        ),
    )
    assert PipelineState.model_validate_json(st.model_dump_json()) == st


def test_sse_envelope_all_events():
    node = {"node_id": "n", "kind": "extract", "status": "running"}
    events = [
        {"type": "run_status", "run_id": "r", "document_id": "d", "status": "running"},
        {"type": "node_update", "run_id": "r", "document_id": "d", "node": node},
        {"type": "document_status", "document_id": "d", "status": "needs_review"},
        {"type": "result_updated", "document_id": "d", "result_id": "x", "version": 2},
        {"type": "artifact_ready", "document_id": "d", "artifact_id": "a", "kind": "layout_index"},
        {"type": "heartbeat"},
    ]
    for i, e in enumerate(events):
        env = SseEnvelope.model_validate(
            {"event_id": f"e{i}", "sequence": i, "ts": T0.isoformat(), "event": e}
        )
        assert env.event.type == e["type"]


def test_compute_cost():
    assert (
        compute_cost(
            TokenUsage(input_tokens=1_000_000, output_tokens=500_000),
            3.0,
            15.0,
            cached_input_cost_per_mtok=0,
        )
        == 10.5
    )
    assert compute_cost(TokenUsage(input_tokens=1), None, 15.0, 0) is None


# ---- result migrations
def test_result_migrations_chain():
    _clear_for_tests()

    @register_migration(DocumentType.BANK_STATEMENT, "1.0", "1.1")
    def _a(d):
        ex = dict(d["extraction"])
        ex["account_holder"] = ex.pop("holder", None)
        return {**d, "extraction": ex}

    @register_migration(DocumentType.BANK_STATEMENT, "1.1", "2.0")
    def _b(d):
        return {**d, "extraction": {**d["extraction"], "currency": "CAD"}}

    old = {
        "document_type": "bank_statement",
        "schema_version": "1.0",
        "extraction": {"holder": "A"},
    }
    new = migrate_result(old, "2.0")
    assert new["schema_version"] == "2.0" and new["extraction"] == {
        "account_holder": "A",
        "currency": "CAD",
    }
    assert old["schema_version"] == "1.0"  # input untouched
    assert migrate_result(new, "2.0") == new
    with pytest.raises(MigrationError):
        migrate_result({**old, "document_type": "invoice"}, "2.0")
    with pytest.raises(MigrationError):
        register_migration(DocumentType.BANK_STATEMENT, "1.0", "9")(lambda d: d)
    _clear_for_tests()
