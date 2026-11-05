# File: apps/api/src/fidp_api/worker.py
"""Background worker daemon: processes queue jobs via PostgreSQL SKIP LOCKED."""

import logging
import signal
import threading
import time
from typing import Any

from fidp_contracts.common import ApiError, new_id, utcnow
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.documents import DocumentStatus
from fidp_contracts.errors import error_from_exception
from fidp_contracts.pipeline.jobs import (
    Job,
    JobKind,
    JobStatus,
    ProcessDocumentJob,
)
from fidp_contracts.pipeline.kinds import NodeStatus
from fidp_contracts.pipeline.runs import DocumentStatusEvent, RunConfigSnapshot, RunStatusEvent
from fidp_contracts.pipeline.state import PipelineState
from fidp_contracts.settings import HitlPolicy, LlmProvider, LlmSelection
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from fidp_api.pipeline.notify import publish_event
from fidp_api.pipeline.runner import PipelineRunner, build_postgres_checkpointer
from fidp_api.providers import FakeProvider, OpenAICompatibleAdapter, OpenRouterAdapter
from fidp_api.providers.base import ProviderRegistry
from fidp_api.storage import LocalStorage, Storage

from .db import (
    models,  # noqa: F401
    queue,
)
from .db.base import Base
from .db.models import DocumentRow, RunRow
from .settings import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("fidp_worker")

settings = get_settings()
engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

_running = True

# Lazy registry and runner components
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
        _registry.register(FakeProvider())
        _registry.register(OpenAICompatibleAdapter())
        _registry.register(OpenRouterAdapter())
    return _registry


def get_worker_runner() -> PipelineRunner:
    """Factory providing the worker daemon with a persistent PostgreSQL checkpointer."""
    global _runner
    if _runner is None:
        if "postgresql" in settings.database_url:
            checkpointer = build_postgres_checkpointer(settings.database_url)
            _runner = PipelineRunner(checkpointer=checkpointer)
        else:
            _runner = PipelineRunner()
    return _runner


def get_worker_storage() -> Storage:
    global _storage
    if _storage is None:
        _storage = LocalStorage(settings.storage_dir)
    return _storage


def _handle_signal(signum: int, frame: Any) -> None:
    global _running
    logger.info("Termination signal received. Shutting down worker gracefully...")
    _running = False


signal.signal(signal.SIGINT, _handle_signal)
signal.signal(signal.SIGTERM, _handle_signal)


class HeartbeatThread(threading.Thread):
    """Periodically sends heartbeats to refresh job lock in PostgreSQL."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        job_id: str,
        worker_id: str,
        interval_s: float,
    ) -> None:
        super().__init__(daemon=True)
        self.session_factory = session_factory
        self.job_id = job_id
        self.worker_id = worker_id
        self.interval_s = interval_s
        self.stop_event = threading.Event()

    def run(self) -> None:
        while not self.stop_event.wait(self.interval_s):
            try:
                with self.session_factory() as session:
                    ok = queue.heartbeat(session, self.job_id, self.worker_id)
                    session.commit()
                    if not ok:
                        logger.warning(f"Heartbeat failed for job {self.job_id} (lease lost)")
                        break
            except Exception as exc:
                logger.error(f"Error executing heartbeat for job {self.job_id}: {exc}")

    def stop(self) -> None:
        self.stop_event.set()


def execute_process_document(
    session: Session,
    job: Job,
    payload: ProcessDocumentJob,
    storage: Storage | None = None,
) -> None:
    logger.info(
        f"Processing document {payload.document_id} for user {payload.user_id} (run_id={payload.run_id})"
    )

    doc = (
        session.execute(select(DocumentRow).where(DocumentRow.document_id == payload.document_id))
        .scalars()
        .one()
    )

    run = session.execute(select(RunRow).where(RunRow.run_id == payload.run_id)).scalars().first()

    config = (
        RunConfigSnapshot.model_validate(run.config)
        if run
        else RunConfigSnapshot(
            document_type=DocumentType(doc.requested_type)
            if doc.requested_type != "auto"
            else DocumentType.BANK_STATEMENT,
            schema_version="1.0",
            pipeline_id="bank_statement.default",
            llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-6-luna"),
            hitl=HitlPolicy(),
        )
    )

    initial_state = PipelineState(
        run_id=payload.run_id,
        document_id=payload.document_id,
        user_id=payload.user_id,
        config=config,
        source_artifact_id=doc.source_artifact_id or "",
    )

    runner = get_worker_runner()
    registry = get_worker_registry()
    storage_inst = storage or get_worker_storage()

    final_state = runner.run(
        state=initial_state,
        session=session,
        storage=storage_inst,
        providers=registry,
    )

    if final_state.error:
        logger.error(
            f"Run {payload.run_id} for document {payload.document_id} failed: "
            f"[{final_state.error.code}] {final_state.error.message}"
        )
        if run:
            run.status = NodeStatus.FAILED.value
            run.error = final_state.error.model_dump(mode="json")
            run.finished_at = utcnow()
        doc.error = final_state.error.model_dump(mode="json")
        doc.updated_at = utcnow()
        session.flush()
        raise PipelineExecutionError(final_state.error)

    if run:
        if final_state.hitl:
            run.status = NodeStatus.WAITING_HUMAN.value
        else:
            run.status = NodeStatus.SUCCEEDED.value
        run.finished_at = utcnow()
        session.flush()


def dispatch_job(
    session_factory: sessionmaker[Session],
    job: Job,
    worker_id: str,
    storage: Storage | None = None,
) -> None:
    """Dispatches a job with an active heartbeat thread and error recording."""
    hb = HeartbeatThread(
        session_factory=session_factory,
        job_id=job.job_id,
        worker_id=worker_id,
        interval_s=min(settings.worker_heartbeat_interval_s, 10.0),
    )
    hb.start()

    try:
        with session_factory() as session:
            if job.kind == JobKind.PROCESS_DOCUMENT:
                assert isinstance(job.payload, ProcessDocumentJob)
                execute_process_document(session, job, job.payload, storage=storage)
            else:
                logger.warning(f"Unhandled job kind: {job.kind.value}")

            queue.complete(session, job.job_id)
            session.commit()
            logger.info(f"Job {job.job_id} completed successfully")

    # In apps/api/src/fidp_api/worker.py (inside dispatch_job exception handler)

    except Exception as exc:
        logger.exception(f"Job {job.job_id} encountered execution error: {exc}")
        api_err = error_from_exception(exc)
        with session_factory() as session:
            updated_job = queue.fail(session, job.job_id, api_err)
            run = None
            doc = None
            if hasattr(job.payload, "run_id"):
                run = session.get(RunRow, job.payload.run_id)
            if hasattr(job.payload, "document_id"):
                doc = session.get(DocumentRow, job.payload.document_id)

            if run:
                run.status = NodeStatus.FAILED.value
                run.error = api_err.model_dump(mode="json")
                run.finished_at = utcnow()

            if doc:
                doc.error = api_err.model_dump(mode="json")
                doc.updated_at = utcnow()
                doc.status = (
                    DocumentStatus.FAILED.value
                    if updated_job.status == JobStatus.FAILED
                    else DocumentStatus.QUEUED.value
                )

                publish_event(
                    session,
                    DocumentStatusEvent(
                        document_id=doc.document_id,
                        status=DocumentStatus(doc.status),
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
                        ),
                        run.run_id,
                    )

            session.commit()
    finally:
        hb.stop()
        hb.join(timeout=1.0)


def run_worker(worker_id: str | None = None) -> None:
    worker_id = worker_id or new_id("worker")
    logger.info(f"FIDP Worker daemon started. ID: {worker_id}")

    with SessionLocal() as session:
        Base.metadata.create_all(bind=engine)

    while _running:
        try:
            with SessionLocal() as session:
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
