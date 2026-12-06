# File: apps/api/src/fidp_api/worker.py
"""Background worker daemon: processes queue jobs via PostgreSQL SKIP LOCKED."""

import hashlib
import logging
import os
import signal
import threading
import time
from datetime import timedelta
from typing import Any, Literal

from fidp_contracts.artifacts import Artifact, ArtifactKind
from fidp_contracts.common import ApiError, new_id, utcnow
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.doctypes.registry import EXTRACTION_MODELS
from fidp_contracts.documents import DocumentStatus, ProcessingMode
from fidp_contracts.errors import error_from_exception
from fidp_contracts.layout import LayoutIndex
from fidp_contracts.llm import (
    TRACING_ATTR_DOCUMENT_ID,
    TRACING_ATTR_RUN_ID,
    TRACING_ATTR_TRACE_ID,
    LlmCallRecord,
    LlmRequest,
    TokenUsage,
)
from fidp_contracts.pipeline.jobs import (
    BatchSubmitJob,
    ExportJob,
    Job,
    JobPayload,
    JobStatus,
    PollProviderBatchJob,
    ProcessDocumentJob,
)
from fidp_contracts.pipeline.kinds import NodeStatus
from fidp_contracts.pipeline.runs import DocumentStatusEvent, RunConfigSnapshot, RunStatusEvent
from fidp_contracts.pipeline.state import (
    ClassifyOutput,
    ExtractOutput,
    GeometryOutput,
    PipelineState,
)
from fidp_contracts.settings import HitlPolicy, LlmProvider, LlmSelection, PrivacyPolicy
from fidp_core.cost import compute_cost
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from fidp_api.pipeline.batch_dispatcher import (
    BatchProviderClient,
    BatchRequestItem,
    get_batch_client,
    parse_batch_payload,
)
from fidp_api.pipeline.notify import publish_event
from fidp_api.pipeline.prompts import build_evidence_text, build_extraction_prompt
from fidp_api.pipeline.runner import (
    PipelineRunner,
    build_postgres_checkpointer,  # noqa: F401 - re-exported for test suites
    get_pipeline_runner,
)
from fidp_api.providers import (
    CohereAdapter,
    FakeProvider,
    OpenAICompatibleAdapter,
    OpenRouterAdapter,
)
from fidp_api.providers.base import ProviderRegistry
from fidp_api.providers.openai_compatible import OpenAIAdapter
from fidp_api.providers.retry import extract_with_schema_retry
from fidp_api.routers.bootstrap import DEFAULT_MODELS
from fidp_api.security import CredentialVault, resolve_api_key
from fidp_api.storage import LocalStorage, Storage
from fidp_api.tracing import (
    get_current_span_id,
    init_worker_opentelemetry,
    parse_traceparent,
    reset_trace_context,
    set_trace_context,
    start_span,
    suppress_otel_instrumentation,
)

from .db import (
    SessionLocal,
    engine,  # noqa: F401 - shared SQLAlchemy pool from db/session.py
    models,  # noqa: F401
    queue,
)
from .db.mapping import artifact_to_row
from .db.models import (
    ArtifactRow,
    CredentialRow,
    DocumentRow,
    ProviderBatchRow,
    RunRow,
    WorkerHeartbeatRow,
)
from .db.usage import record_call
from .settings import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("fidp_worker")

settings = get_settings()

_running = True
_BATCH_IMMEDIATE_THRESHOLD = 20
_BATCH_DEBOUNCE_S = 30
_BATCH_POLL_INTERVAL_S = 60

_registry: ProviderRegistry | None = None
_runner: PipelineRunner | None = None
_storage: Storage | None = None


class PipelineExecutionError(Exception):
    """Raised when pipeline graph execution terminates in an error state."""

    def __init__(self, api_error: ApiError) -> None:
        super().__init__(api_error.message)
        self.api_error = api_error


def get_worker_registry() -> ProviderRegistry:
    global _registry
    if _registry is None:
        _registry = ProviderRegistry()
        if os.environ.get("FIDP_USE_FAKE_LLM", "").lower() in ("true", "1"):
            _registry.register(FakeProvider())
        else:
            _registry.register(OpenAIAdapter())
        _registry.register(CohereAdapter())
        _registry.register(OpenAICompatibleAdapter())
        _registry.register(OpenRouterAdapter())
    return _registry


def get_worker_runner() -> PipelineRunner:
    global _runner
    if _runner is None:
        _runner = get_pipeline_runner(settings.database_url)
    return _runner


def get_worker_storage() -> Storage:
    global _storage
    if _storage is None:
        _storage = LocalStorage(settings.storage_dir)
    return _storage


class HeartbeatThread(threading.Thread):
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        job_id: str,
        worker_id: str,
        fence_token: int,
        interval_s: float,
    ) -> None:
        super().__init__(daemon=True)
        self.session_factory = session_factory
        self.job_id = job_id
        self.worker_id = worker_id
        self.fence_token = fence_token
        self.interval_s = interval_s
        self.stop_event = threading.Event()

    def run(self) -> None:
        while not self.stop_event.wait(self.interval_s):
            try:
                with self.session_factory() as session:
                    ok = queue.heartbeat(
                        session,
                        self.job_id,
                        self.worker_id,
                        fence_token=self.fence_token,
                    )
                    session.commit()
                    if not ok:
                        logger.warning(
                            f"Heartbeat failed for job {self.job_id} (lease or fence token lost)."
                        )
                        break
            except Exception as exc:
                logger.error(f"Error executing heartbeat for job {self.job_id}: {exc}")

    def stop(self) -> None:
        self.stop_event.set()


def _record_worker_heartbeat(
    session: Session, worker_id: str, active_job_id: str | None = None
) -> None:
    now = utcnow()
    row = session.get(WorkerHeartbeatRow, worker_id)
    if row is None:
        session.add(
            WorkerHeartbeatRow(
                worker_id=worker_id,
                last_seen_at=now,
                active_job_id=active_job_id,
            )
        )
    else:
        row.last_seen_at = now
        row.active_job_id = active_job_id


def _resolve_batch_api_key(
    session: Session, selection: LlmSelection, user_id: str, org_id: str | None
) -> SecretStr | None:
    key = resolve_api_key(
        session,
        selection.credential_id,
        user_id,
        expected_provider=selection.provider,
        org_id=org_id,
    )
    if key:
        return key
    cred_row = (
        session.execute(
            select(CredentialRow)
            .where(
                CredentialRow.user_id == user_id,
                CredentialRow.provider == selection.provider.value,
                CredentialRow.status == "active",
            )
            .order_by(CredentialRow.created_at.desc())
        )
        .scalars()
        .first()
    )
    if cred_row:
        return CredentialVault().decrypt_key(cred_row.encrypted_key)
    return None


def _batch_discounted_cost(usage: TokenUsage, selection: LlmSelection) -> float | None:
    entry = next(
        (
            m
            for m in DEFAULT_MODELS
            if m.provider == selection.provider and m.model == selection.model
        ),
        None,
    )
    if entry is None:
        return None
    full_cost = compute_cost(
        usage,
        entry.input_cost_per_mtok,
        entry.output_cost_per_mtok,
        entry.cached_input_cost_per_mtok,
    )
    return round(full_cost * 0.5, 6) if full_cost is not None else None


def _handle_terminal_state(
    session: Session,
    doc_id: str,
    run_id: str,
    run: RunRow | None,
    final_state: PipelineState,
) -> None:
    if final_state.hitl is not None:
        if run:
            run.status = NodeStatus.WAITING_HUMAN.value
            run.finished_at = utcnow()
        session.flush()
        session.commit()
        return

    session.flush()
    latest_doc = (
        session.execute(select(DocumentRow).where(DocumentRow.document_id == doc_id))
        .scalars()
        .one()
    )
    if (
        latest_doc.status == DocumentStatus.NEEDS_REVIEW.value
        and latest_doc.current_result_id
        and final_state.error is None
    ):
        if run:
            run.status = NodeStatus.WAITING_HUMAN.value
            run.finished_at = utcnow()
        session.commit()
        return

    if final_state.error:
        session.rollback()
        doc = (
            session.execute(select(DocumentRow).where(DocumentRow.document_id == doc_id))
            .scalars()
            .one()
        )
        run_obj = session.execute(select(RunRow).where(RunRow.run_id == run_id)).scalars().first()
        if run_obj:
            run_obj.status = NodeStatus.FAILED.value
            run_obj.error = final_state.error.model_dump(mode="json")
            run_obj.finished_at = utcnow()
        doc.status = DocumentStatus.FAILED.value
        doc.error = final_state.error.model_dump(mode="json")
        doc.updated_at = utcnow()
        session.commit()
        raise PipelineExecutionError(final_state.error)

    if run:
        run.status = NodeStatus.SUCCEEDED.value
        run.finished_at = utcnow()
        session.flush()


def execute_process_document(
    session: Session,
    job: Job[Any],
    payload: ProcessDocumentJob,
    storage: Storage | None = None,
) -> None:
    trace_id = payload.trace_id or job.job_id
    tokens = set_trace_context(trace_id)
    raw_trace = payload.trace_id or job.job_id
    trace_id, _ = parse_traceparent(raw_trace) if raw_trace.startswith("00-") else (raw_trace, None)
    parent_tp = raw_trace if raw_trace.startswith("00-") else None
    tokens = set_trace_context(trace_id)

    try:
        with start_span(
            "worker.process_document",
            {
                TRACING_ATTR_DOCUMENT_ID: payload.document_id,
                TRACING_ATTR_RUN_ID: payload.run_id,
                TRACING_ATTR_TRACE_ID: trace_id,
            },
            parent_traceparent=parent_tp,
        ):
            doc = (
                session.execute(
                    select(DocumentRow).where(DocumentRow.document_id == payload.document_id)
                )
                .scalars()
                .one()
            )
            run = (
                session.execute(select(RunRow).where(RunRow.run_id == payload.run_id))
                .scalars()
                .first()
            )
            # Close read transaction before invoking checkpointer / graph nodes
            session.commit()

            runner = get_worker_runner()
            registry = get_worker_registry()
            storage_inst = storage or get_worker_storage()

            fallback_type: DocumentType = (
                DocumentType(doc.requested_type)
                if doc.requested_type and doc.requested_type != "auto"
                else DocumentType.BANK_STATEMENT
            )

            config = (
                RunConfigSnapshot.model_validate(run.config)
                if run and run.config
                else RunConfigSnapshot(
                    document_type=fallback_type,
                    schema_version="1.0",
                    pipeline_id=f"{fallback_type.value}.default",
                    llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-4o-mini"),
                    hitl=HitlPolicy(),
                    privacy=PrivacyPolicy(),
                )
            )

            initial_state = PipelineState(
                run_id=payload.run_id,
                document_id=payload.document_id,
                user_id=payload.user_id,
                org_id=doc.org_id,
                config=config,
                source_artifact_id=doc.source_artifact_id or "",
            )

            runner = get_worker_runner()
            registry = get_worker_registry()
            storage_inst = storage or get_worker_storage()

            # ---- Batch mode: Phase 1 (ingest -> geometry -> classify) ----
            if doc.processing_mode == ProcessingMode.BATCH.value:
                pre_state = runner.run_pre_extract(
                    state=initial_state,
                    session=session,
                    storage=storage_inst,
                    providers=registry,
                )
                if pre_state.error:
                    _handle_terminal_state(
                        session, payload.document_id, payload.run_id, run, pre_state
                    )
                    return

                assert pre_state.geometry is not None
                assert pre_state.classify is not None
                if run:
                    run.config = pre_state.config.model_dump(mode="json")

                layout_art = (
                    session.execute(
                        select(ArtifactRow).where(
                            ArtifactRow.artifact_id == pre_state.geometry.layout_artifact_id
                        )
                    )
                    .scalars()
                    .one()
                )
                layout = LayoutIndex.model_validate_json(storage_inst.get(layout_art.storage_uri))
                evidence_bytes = build_evidence_text(layout).encode("utf-8")
                ev_uri = storage_inst.put(doc.user_id, evidence_bytes, "txt")
                ev_art_id = new_id("art")
                session.add(
                    artifact_to_row(
                        Artifact(
                            artifact_id=ev_art_id,
                            document_id=doc.document_id,
                            run_id=payload.run_id,
                            kind=ArtifactKind.EVIDENCE_TEXT,
                            storage_uri=ev_uri,
                            sha256=hashlib.sha256(evidence_bytes).hexdigest(),
                            size_bytes=len(evidence_bytes),
                            content_type="text/plain; charset=utf-8",
                            created_at=utcnow(),
                        )
                    )
                )

                now = utcnow()
                batch_row = (
                    session.execute(
                        select(ProviderBatchRow)
                        .where(
                            ProviderBatchRow.user_id == doc.user_id,
                            ProviderBatchRow.provider == pre_state.config.llm.provider.value,
                            ProviderBatchRow.model == pre_state.config.llm.model,
                            ProviderBatchRow.status == "collecting",
                        )
                        .order_by(ProviderBatchRow.created_at.asc())
                    )
                    .scalars()
                    .first()
                )
                if batch_row is None:
                    batch_row = ProviderBatchRow(
                        batch_id=new_id("pbat"),
                        user_id=doc.user_id,
                        org_id=doc.org_id,
                        provider=pre_state.config.llm.provider.value,
                        model=pre_state.config.llm.model,
                        status="collecting",
                        document_runs=[],
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(batch_row)
                    session.flush()

                entry = {
                    "document_id": doc.document_id,
                    "run_id": payload.run_id,
                    "custom_id": f"{doc.document_id}|{payload.run_id}",
                    "document_type": pre_state.config.document_type.value,
                    "layout_artifact_id": pre_state.geometry.layout_artifact_id,
                    "evidence_artifact_id": ev_art_id,
                    "page_count": pre_state.geometry.page_count,
                    "word_count": pre_state.geometry.word_count,
                    "table_rows": pre_state.geometry.table_rows,
                    "classify": pre_state.classify.model_dump(mode="json"),
                }
                batch_row.document_runs = [*list(batch_row.document_runs or []), entry]
                batch_row.updated_at = now
                session.flush()

                submit_at = (
                    now
                    if len(batch_row.document_runs) >= _BATCH_IMMEDIATE_THRESHOLD
                    else now + timedelta(seconds=_BATCH_DEBOUNCE_S)
                )
                queue.enqueue(
                    session,
                    payload=BatchSubmitJob(batch_id=batch_row.batch_id, user_id=doc.user_id),
                    run_after=submit_at,
                    idempotency_key=f"batch_submit_{batch_row.batch_id}",
                    now=now,
                )
                session.commit()
                return

            # ---- Standard realtime mode ----
            final_state = runner.run(
                state=initial_state,
                session=session,
                storage=storage_inst,
                providers=registry,
            )
            _handle_terminal_state(session, payload.document_id, payload.run_id, run, final_state)
    finally:
        reset_trace_context(tokens)


def execute_batch_submit(
    session: Session,
    job: Job[Any],
    payload: BatchSubmitJob,
    storage: Storage | None = None,
    batch_client: BatchProviderClient | None = None,
) -> None:
    batch = session.get(ProviderBatchRow, payload.batch_id)
    if not batch or batch.status != "collecting" or not batch.document_runs:
        return

    storage_inst = storage or get_worker_storage()
    items: list[BatchRequestItem] = []
    first_selection: LlmSelection | None = None

    for entry in batch.document_runs:
        doc_id = str(entry["document_id"])
        run_id = str(entry["run_id"])
        run_row = session.get(RunRow, run_id)
        run_cfg = (
            RunConfigSnapshot.model_validate(run_row.config) if run_row and run_row.config else None
        )
        if run_cfg and first_selection is None:
            first_selection = run_cfg.llm

        ev_art = session.get(ArtifactRow, str(entry["evidence_artifact_id"]))
        if not ev_art:
            continue
        evidence_text = storage_inst.get(ev_art.storage_uri).decode("utf-8")
        doc_type = DocumentType(str(entry["document_type"]))
        sys_prompt, user_prompt = build_extraction_prompt(
            doc_type,
            evidence_text,
            privacy=run_cfg.privacy if run_cfg else None,
        )
        items.append(
            BatchRequestItem(
                custom_id=str(entry["custom_id"]),
                document_id=doc_id,
                run_id=run_id,
                document_type=doc_type,
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
                json_schema=EXTRACTION_MODELS[doc_type].model_json_schema(),
            )
        )

    if not items:
        return

    selection = first_selection or LlmSelection(
        provider=LlmProvider(batch.provider),
        model=batch.model,
    )
    client = batch_client or get_batch_client(selection.provider)
    api_key = _resolve_batch_api_key(session, selection, batch.user_id, batch.org_id)

    manifest_bytes = client.build_manifest_bytes(items, selection)
    batch.input_artifact_uri = storage_inst.put(batch.user_id, manifest_bytes, "jsonl")

    provider_batch_id = client.submit_batch(items, selection, api_key)
    now = utcnow()
    batch.provider_batch_id = provider_batch_id
    batch.status = "submitted"
    batch.updated_at = now
    session.flush()

    queue.enqueue(
        session,
        payload=PollProviderBatchJob(
            batch_id=batch.batch_id,
            provider_batch_id=provider_batch_id,
            user_id=batch.user_id,
        ),
        run_after=now + timedelta(seconds=_BATCH_POLL_INTERVAL_S),
        idempotency_key=f"poll_batch_{batch.batch_id}",
        now=now,
    )
    session.commit()


def execute_poll_provider_batch(
    session: Session,
    job: Job[Any],
    payload: PollProviderBatchJob,
    worker_id: str,
    storage: Storage | None = None,
    batch_client: BatchProviderClient | None = None,
) -> Literal["completed", "rescheduled"]:
    batch = session.get(ProviderBatchRow, payload.batch_id)
    if not batch:
        return "completed"

    selection = LlmSelection(provider=LlmProvider(batch.provider), model=batch.model)
    for entry in batch.document_runs:
        run_row = session.get(RunRow, str(entry["run_id"]))
        if run_row and run_row.config:
            selection = RunConfigSnapshot.model_validate(run_row.config).llm
            break

    client = batch_client or get_batch_client(selection.provider)
    api_key = _resolve_batch_api_key(session, selection, batch.user_id, batch.org_id)
    poll_res = client.poll_batch(payload.provider_batch_id, selection, api_key)
    now = utcnow()

    if poll_res.status == "in_progress":
        batch.status = "in_progress"
        batch.updated_at = now
        queue.reschedule(
            session,
            job.job_id,
            run_after=now + timedelta(seconds=_BATCH_POLL_INTERVAL_S),
            worker_id=worker_id,
            fence_token=job.fence_token,
            now=now,
        )
        session.commit()
        return "rescheduled"

    if poll_res.status == "failed":
        err = ApiError(
            code="provider_unavailable",
            message=poll_res.errors.get("_batch", "Provider batch failed."),
            retryable=False,
        )
        batch.status = "failed"
        batch.error = err.model_dump(mode="json")
        batch.updated_at = now
        batch.finished_at = now
        for entry in batch.document_runs:
            doc = session.get(DocumentRow, str(entry["document_id"]))
            run_obj = session.get(RunRow, str(entry["run_id"]))
            if run_obj:
                run_obj.status = NodeStatus.FAILED.value
                run_obj.error = err.model_dump(mode="json")
                run_obj.finished_at = now
                publish_event(
                    session,
                    RunStatusEvent(
                        run_id=run_obj.run_id,
                        document_id=str(entry["document_id"]),
                        status=NodeStatus.FAILED,
                        user_id=batch.user_id,
                        org_id=batch.org_id,
                    ),
                    run_obj.run_id,
                )
            if doc:
                doc.status = DocumentStatus.FAILED.value
                doc.error = err.model_dump(mode="json")
                doc.updated_at = now
                publish_event(
                    session,
                    DocumentStatusEvent(
                        document_id=doc.document_id,
                        status=DocumentStatus.FAILED,
                        user_id=doc.user_id,
                        org_id=doc.org_id,
                    ),
                    str(entry["run_id"]),
                )
        session.commit()
        return "completed"

    # ---- Completed batch: validate each item, run realtime repair fallback if malformed, resume Phase 2 ----
    storage_inst = storage or get_worker_storage()
    if poll_res.raw_output:
        batch.output_artifact_uri = storage_inst.put(batch.user_id, poll_res.raw_output, "jsonl")

    runner = get_worker_runner()
    registry = get_worker_registry()

    for entry in batch.document_runs:
        doc_id = str(entry["document_id"])
        run_id = str(entry["run_id"])
        cid = str(entry["custom_id"])
        doc_type = DocumentType(str(entry["document_type"]))

        doc = session.get(DocumentRow, doc_id)
        run_obj = session.get(RunRow, run_id)
        if not doc or not run_obj:
            continue

        cfg = RunConfigSnapshot.model_validate(run_obj.config)
        raw_text = poll_res.results_by_custom_id.get(cid)
        usage = poll_res.usage_by_custom_id.get(cid, TokenUsage())
        repairs = 0

        try:
            if raw_text is None:
                raise ValueError(poll_res.errors.get(cid, f"Missing batch result for {cid}"))
            validated_payload, evidence, self_conf = parse_batch_payload(raw_text, doc_type)
            cost_usd = _batch_discounted_cost(usage, cfg.llm)
        except Exception:
            # Single-item realtime repair fallback
            ev_art = session.get(ArtifactRow, str(entry["evidence_artifact_id"]))
            evidence_text = storage_inst.get(ev_art.storage_uri).decode("utf-8") if ev_art else ""
            sys_prompt, user_prompt = build_extraction_prompt(
                doc_type, evidence_text, privacy=cfg.privacy
            )
            adapter = registry.get(cfg.llm.provider)
            validated_payload, resp, repairs = extract_with_schema_retry(
                adapter=adapter,
                request=LlmRequest(
                    model=cfg.llm.model,
                    prompt=user_prompt,
                    system_prompt=sys_prompt,
                    temperature=cfg.llm.temperature,
                ),
                selection=cfg.llm,
                doc_type=doc_type,
                api_key=api_key,
                max_repairs=1,
            )
            usage = resp.usage
            evidence = {}
            self_conf = {}
            if resp.parsed and isinstance(resp.parsed, dict):
                raw_ev = resp.parsed.get("evidence")
                if isinstance(raw_ev, dict):
                    evidence = {
                        str(k): ([str(x) for x in v] if isinstance(v, list) else [str(v)])
                        for k, v in raw_ev.items()
                    }
            cost_usd = (
                resp.cost_usd
                if resp.cost_usd is not None
                else _batch_discounted_cost(usage, cfg.llm)
            )

        call_rec = LlmCallRecord(
            call_id=new_id("call"),
            user_id=doc.user_id,
            document_id=doc_id,
            run_id=run_id,
            node_id="extract",
            provider=cfg.llm.provider,
            model=cfg.llm.model,
            usage=usage,
            cost_usd=cost_usd,
            latency_ms=0,
            status="success",
            trace_id=run_obj.trace_id,
            span_id=get_current_span_id(),
            started_at=now,
        )
        record_call(session, call_rec)
        session.flush()

        post_state = PipelineState(
            run_id=run_id,
            document_id=doc_id,
            user_id=doc.user_id,
            org_id=doc.org_id,
            config=cfg,
            source_artifact_id=doc.source_artifact_id,
            geometry=GeometryOutput(
                layout_artifact_id=str(entry["layout_artifact_id"]),
                page_count=int(entry["page_count"]),
                word_count=int(entry["word_count"]),
                table_rows=int(entry["table_rows"]),
            ),
            classify=ClassifyOutput.model_validate(entry["classify"]),
            extract=ExtractOutput(
                llm_call=call_rec,
                extraction=validated_payload.model_dump(mode="json"),
                evidence=evidence,
                self_confidence=self_conf,
                schema_valid=True,
                repair_attempts=repairs,
            ),
        )
        final_state = runner.run_post_extract(post_state, session, storage_inst, registry)
        _handle_terminal_state(session, doc_id, run_id, run_obj, final_state)

    batch.status = "completed"
    batch.updated_at = utcnow()
    batch.finished_at = utcnow()
    session.commit()
    return "completed"


def _mark_target_failed_or_requeued(
    session: Session,
    *,
    doc_id: str | None,
    run_id: str | None,
    api_err: ApiError,
    is_terminal_failure: bool,
) -> None:
    now = utcnow()
    run = session.get(RunRow, run_id) if run_id else None
    doc = session.get(DocumentRow, doc_id) if doc_id else None

    if run:
        run.status = NodeStatus.FAILED.value
        run.error = api_err.model_dump(mode="json")
        run.finished_at = now

    if doc:
        doc.error = api_err.model_dump(mode="json")
        doc.updated_at = now
        doc.status = (
            DocumentStatus.FAILED.value if is_terminal_failure else DocumentStatus.QUEUED.value
        )

        publish_event(
            session,
            DocumentStatusEvent(
                document_id=doc.document_id,
                status=DocumentStatus(doc.status),
                user_id=doc.user_id,
                org_id=doc.org_id,
            ),
            run.run_id if run else None,
        )
        if run:
            publish_event(
                session,
                RunStatusEvent(
                    run_id=run.run_id,
                    document_id=doc.document_id,
                    status=NodeStatus.FAILED,
                    user_id=doc.user_id,
                    org_id=doc.org_id,
                ),
                run.run_id,
            )


def dispatch_job(
    session_factory: sessionmaker[Session],
    job: Job[JobPayload],
    worker_id: str,
    storage: Storage | None = None,
    batch_client: BatchProviderClient | None = None,
) -> None:
    get_worker_runner()
    hb = HeartbeatThread(
        session_factory=session_factory,
        job_id=job.job_id,
        worker_id=worker_id,
        fence_token=job.fence_token,
        interval_s=min(settings.worker_heartbeat_interval_s, 10.0),
    )
    hb.start()

    try:
        with session_factory() as session:
            outcome: Literal["completed", "rescheduled"] = "completed"
            match job.payload:
                case ProcessDocumentJob() as p_doc:
                    execute_process_document(session, job, p_doc, storage=storage)
                case BatchSubmitJob() as p_sub:
                    execute_batch_submit(
                        session, job, p_sub, storage=storage, batch_client=batch_client
                    )
                case PollProviderBatchJob() as p_poll:
                    outcome = execute_poll_provider_batch(
                        session,
                        job,
                        p_poll,
                        worker_id=worker_id,
                        storage=storage,
                        batch_client=batch_client,
                    )
                case _:
                    logger.warning(f"Unhandled job kind: {job.kind.value}")

            if outcome != "rescheduled":
                queue.complete(
                    session,
                    job.job_id,
                    worker_id=worker_id,
                    fence_token=job.fence_token,
                )
                session.commit()
                logger.info(f"Job {job.job_id} completed successfully (fence={job.fence_token})")

    except Exception as exc:
        logger.exception(f"Job {job.job_id} encountered execution error: {exc}")
        api_err = error_from_exception(exc)
        with session_factory() as session:
            updated_job = queue.fail(session, job.job_id, api_err)
            is_terminal = updated_job.status == JobStatus.FAILED

            match job.payload:
                case ProcessDocumentJob() as p_doc:
                    _mark_target_failed_or_requeued(
                        session,
                        doc_id=p_doc.document_id,
                        run_id=p_doc.run_id,
                        api_err=api_err,
                        is_terminal_failure=is_terminal,
                    )
                case ExportJob() as p_exp:
                    _mark_target_failed_or_requeued(
                        session,
                        doc_id=p_exp.document_id,
                        run_id=None,
                        api_err=api_err,
                        is_terminal_failure=is_terminal,
                    )
                case BatchSubmitJob() | PollProviderBatchJob() as p_batch:
                    if is_terminal:
                        batch = session.get(ProviderBatchRow, p_batch.batch_id)
                        if batch:
                            now = utcnow()
                            batch.status = "failed"
                            batch.error = api_err.model_dump(mode="json")
                            batch.updated_at = now
                            batch.finished_at = now
                            for entry in batch.document_runs:
                                _mark_target_failed_or_requeued(
                                    session,
                                    doc_id=str(entry.get("document_id", "")) or None,
                                    run_id=str(entry.get("run_id", "")) or None,
                                    api_err=api_err,
                                    is_terminal_failure=True,
                                )
                case _:
                    pass

            session.commit()
    finally:
        hb.stop()
        hb.join(timeout=1.0)


def _install_signal_handlers() -> None:
    def _handle_signal(signum: int, frame: Any) -> None:
        global _running
        if not _running:
            logger.warning("Second termination signal received; forcing immediate exit.")
            raise SystemExit(130)
        logger.info("Termination signal received. Shutting down worker gracefully...")
        _running = False

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)


def run_worker(worker_id: str | None = None) -> None:
    _install_signal_handlers()
    init_worker_opentelemetry()
    # Run PostgresSaver.setup() once cleanly before any job transactions start
    get_worker_runner()
    worker_id = worker_id or new_id("worker")
    logger.info(f"FIDP Worker daemon started. ID: {worker_id}")

    while _running:
        try:
            # with SessionLocal() as session:
            with suppress_otel_instrumentation(), SessionLocal() as session:
                stale_count = queue.reclaim_stale(
                    session, lease_duration_s=settings.worker_heartbeat_interval_s * 2
                )
                if stale_count:
                    logger.info(f"Reclaimed {stale_count} stale job(s)")
                session.commit()

                job = queue.claim(
                    session,
                    worker_id=worker_id,
                    lease_duration_s=settings.worker_heartbeat_interval_s * 2,
                )
                _record_worker_heartbeat(session, worker_id, job.job_id if job else None)
                session.commit()

            if job:
                logger.info(f"Claimed job {job.job_id} of kind {job.kind.value}")
                dispatch_job(SessionLocal, job, worker_id)
            else:
                time.sleep(settings.worker_poll_interval_s)
        except Exception as exc:
            logger.error(f"Worker iteration error: {exc}")
            time.sleep(settings.worker_poll_interval_s)

    logger.info("Worker daemon stopped.")


if __name__ == "__main__":
    run_worker()
