# apps/api/tests/test_queue_resilience.py

import concurrent.futures
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from fidp_api.db import queue
from fidp_api.db.base import Base
from fidp_api.db.models import JobRow
from fidp_api.settings import get_settings
from fidp_contracts.common import utcnow
from fidp_contracts.pipeline.jobs import (
    JobStatus,
    ProcessDocumentJob,
    RetryPolicy,
)
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool


@pytest.fixture
def session_factory(tmp_path: Path):
    """Uses local PostgreSQL if available (native SKIP LOCKED), otherwise file-based SQLite."""
    settings = get_settings()
    pg_url = settings.database_url.replace("@postgres:", "@localhost:")

    engine = None
    try:
        test_engine = create_engine(pg_url, poolclass=NullPool, pool_pre_ping=True)
        with test_engine.connect():
            pass
        engine = test_engine
    except Exception:
        db_file = tmp_path / "queue_resilience.db"
        engine = create_engine(
            f"sqlite:///{db_file}",
            connect_args={"check_same_thread": False, "timeout": 30.0},
            poolclass=NullPool,
        )

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory

    # Clean up test rows
    with factory() as session:
        session.query(JobRow).delete()
        session.commit()
    engine.dispose()


def test_concurrent_worker_claims_no_duplicates(session_factory) -> None:
    """Verify that multiple concurrent workers claiming from a pool never process duplicate jobs."""
    total_jobs = 10
    worker_count = 3

    with session_factory() as session:
        for i in range(total_jobs):
            payload = ProcessDocumentJob(
                document_id=f"doc_{i}",
                run_id=f"run_{i}",
                user_id="usr_tenant_1",
            )
            queue.enqueue(session, payload, priority=i)
        session.commit()

    claimed_job_ids: list[str] = []
    lock = threading.Lock()

    def worker_claim_loop(worker_id: str):
        local_claims = []
        while True:
            with session_factory() as session:
                job = queue.claim(session, worker_id=worker_id)
                session.commit()
                if not job:
                    break
                local_claims.append(job.job_id)
                queue.complete(session, job.job_id)
                session.commit()

        with lock:
            claimed_job_ids.extend(local_claims)

    with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = [executor.submit(worker_claim_loop, f"worker_{i}") for i in range(worker_count)]
        concurrent.futures.wait(futures)

    # Invariants: Every job was claimed exactly once
    assert len(claimed_job_ids) == total_jobs
    assert len(set(claimed_job_ids)) == total_jobs


def test_stale_job_reclaimed_after_simulated_crash(session_factory):
    """Simulate a worker crash mid-job.

    Verify reap resets it to queued so a new worker can claim and complete it.
    """
    with session_factory() as session:
        payload = ProcessDocumentJob(
            document_id="doc_crash_test",
            run_id="run_crash_test",
            user_id="usr_tenant_1",
        )
        job = queue.enqueue(session, payload)
        # Atomically claim in the same session before commit so background Docker workers cannot claim it
        claimed = queue.claim(session, worker_id="worker_dead", lease_duration_s=10.0)
        session.commit()
        assert claimed is not None
        assert claimed.job_id == job.job_id
        assert claimed.attempts == 1

    # Simulate crash: worker_dead stops sending heartbeats.
    # Fast forward time beyond lease duration (15 seconds later)
    now_crashed = utcnow() + timedelta(seconds=15)

    with session_factory() as session:
        # Reaper runs
        reclaimed_count = queue.reclaim_stale(session, lease_duration_s=10.0, now=now_crashed)
        session.commit()
        assert reclaimed_count == 1

        # Check job is back in queued status
        reclaimed_row = (
            session.execute(select(JobRow).where(JobRow.job_id == job.job_id)).scalars().one()
        )
        assert reclaimed_row.status == JobStatus.QUEUED.value
        assert reclaimed_row.locked_by is None

        # Worker 2 successfully claims and finishes the job
        job_worker_2 = queue.claim(
            session, worker_id="worker_alive", now=now_crashed + timedelta(seconds=1)
        )
        assert job_worker_2 is not None
        assert job_worker_2.job_id == job.job_id
        assert job_worker_2.attempts == 2

        queue.complete(session, job_worker_2.job_id)
        session.commit()

        final_row = (
            session.execute(select(JobRow).where(JobRow.job_id == job.job_id)).scalars().one()
        )
        assert final_row.status == JobStatus.SUCCEEDED.value


def test_stale_job_fails_when_max_attempts_exceeded(session_factory):
    """Verify that jobs abandoning past max_attempts transition to failed with worker_timeout."""
    policy = RetryPolicy(max_attempts=2)

    with session_factory() as session:
        payload = ProcessDocumentJob(
            document_id="doc_timeout_test",
            run_id="run_timeout_test",
            user_id="usr_tenant_1",
        )
        job = queue.enqueue(session, payload, policy=policy)
        # Atomically claim in the same session before commit
        claimed = queue.claim(session, worker_id="worker_dead_1", lease_duration_s=10.0)
        session.commit()
        assert claimed is not None
        assert claimed.job_id == job.job_id

    now_1 = utcnow() + timedelta(seconds=15)
    with session_factory() as session:
        queue.reclaim_stale(session, policy=policy, lease_duration_s=10.0, now=now_1)
        session.commit()

        # Attempt 2: claimed and abandoned
        claimed_2 = queue.claim(
            session, worker_id="worker_dead_2", lease_duration_s=10.0, now=now_1
        )
        session.commit()
        assert claimed_2 is not None

    now_2 = now_1 + timedelta(seconds=15)
    with session_factory() as session:
        reclaimed = queue.reclaim_stale(session, policy=policy, lease_duration_s=10.0, now=now_2)
        session.commit()
        assert reclaimed == 1

        final_row = (
            session.execute(select(JobRow).where(JobRow.job_id == job.job_id)).scalars().one()
        )
        assert final_row.status == JobStatus.FAILED.value
        assert final_row.last_error is not None
        assert final_row.last_error["details"]["reason"] == "worker_timeout"
