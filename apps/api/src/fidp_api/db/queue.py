# FILE: apps/api/src/fidp_api/db/queue.py
"""Postgres-backed job queue: SELECT ... FOR UPDATE SKIP LOCKED,
retries with backoff, stale-lock recovery.
Synchronous Session API (workers are plain processes; FastAPI calls it from a threadpool)."""

from datetime import datetime, timedelta

from fidp_contracts.common import ApiError, new_id, utcnow
from fidp_contracts.errors import ErrorCode, make_error
from fidp_contracts.pipeline.jobs import Job, JobKind, JobPayload, JobStatus, RetryPolicy
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .mapping import job_from_row, job_to_row
from .models import JobRow


def enqueue(
    s: Session,
    payload: JobPayload,
    *,
    priority: int = 0,
    run_after: datetime | None = None,
    idempotency_key: str | None = None,
    policy: RetryPolicy | None = None,
    now: datetime | None = None,
) -> Job:
    """Insert a job. With an idempotency key, a second enqueue returns the existing job instead."""
    now = now or utcnow()
    if idempotency_key:
        existing = (
            s.execute(select(JobRow).where(JobRow.idempotency_key == idempotency_key))
            .scalars()
            .first()
        )
        if existing:
            return job_from_row(existing)
    job = Job(
        job_id=new_id("job"),
        kind=JobKind(payload.kind),
        priority=priority,
        payload=payload,
        idempotency_key=idempotency_key,
        max_attempts=(policy or RetryPolicy()).max_attempts,
        run_after=run_after or now,
        created_at=now,
        updated_at=now,
    )
    try:
        with s.begin_nested():
            s.add(job_to_row(job))
    except IntegrityError:  # lost a race on the idempotency key
        return job_from_row(
            s.execute(select(JobRow).where(JobRow.idempotency_key == idempotency_key))
            .scalars()
            .one()
        )
    return job


def claim(
    s: Session, worker_id: str, *, kinds: list[JobKind] | None = None, now: datetime | None = None
) -> Job | None:
    """Atomically take the highest-priority runnable job. Concurrent workers skip rows others hold."""
    now = now or utcnow()
    q = (
        select(JobRow)
        .where(JobRow.status == JobStatus.QUEUED.value, JobRow.run_after <= now)
        .order_by(
            JobRow.priority.desc(),
            JobRow.run_after.asc(),
            JobRow.created_at.asc(),
            JobRow.job_id.asc(),  # Deterministic tie-breaker
        )
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if kinds:
        q = q.where(JobRow.kind.in_([k.value for k in kinds]))
    row = s.execute(q).scalars().first()
    if row is None:
        return None
    row.status, row.attempts, row.locked_by, row.locked_at, row.updated_at = (
        JobStatus.RUNNING.value,
        row.attempts + 1,
        worker_id,
        now,
        now,
    )
    s.flush()
    return job_from_row(row)


def _get(s: Session, job_id: str) -> JobRow:
    return (
        s.execute(select(JobRow).where(JobRow.job_id == job_id).with_for_update()).scalars().one()
    )


def heartbeat(s: Session, job_id: str, worker_id: str, now: datetime | None = None) -> bool:
    row = _get(s, job_id)
    if row.status != JobStatus.RUNNING.value or row.locked_by != worker_id:
        return False
    row.locked_at = now or utcnow()
    return True


def complete(s: Session, job_id: str, now: datetime | None = None) -> Job:
    row = _get(s, job_id)
    row.status, row.locked_by, row.locked_at, row.updated_at = (
        JobStatus.SUCCEEDED.value,
        None,
        None,
        now or utcnow(),
    )
    return job_from_row(row)


def fail(
    s: Session,
    job_id: str,
    error: ApiError,
    *,
    policy: RetryPolicy | None = None,
    now: datetime | None = None,
) -> Job:
    """Retry with exponential backoff when the error is retryable and attempts remain; otherwise fail."""
    now, policy = now or utcnow(), policy or RetryPolicy()
    row = _get(s, job_id)
    row.last_error, row.locked_by, row.locked_at, row.updated_at = (
        error.model_dump(mode="json"),
        None,
        None,
        now,
    )
    if error.retryable and row.attempts < row.max_attempts:
        row.status, row.run_after = (
            JobStatus.QUEUED.value,
            now + timedelta(seconds=policy.delay_for(row.attempts)),
        )
    else:
        row.status = JobStatus.FAILED.value
    return job_from_row(row)


def cancel(s: Session, job_id: str, now: datetime | None = None) -> bool:
    row = _get(s, job_id)
    if row.status in (JobStatus.SUCCEEDED.value, JobStatus.FAILED.value, JobStatus.CANCELLED.value):
        return False
    row.status, row.locked_by, row.locked_at, row.updated_at = (
        JobStatus.CANCELLED.value,
        None,
        None,
        now or utcnow(),
    )
    return True


def reclaim_stale(
    s: Session, *, policy: RetryPolicy | None = None, now: datetime | None = None
) -> int:
    """Recover jobs whose worker died (no heartbeat). Re-queue, or fail if attempts are exhausted."""
    now, policy = now or utcnow(), policy or RetryPolicy()
    cutoff = now - timedelta(seconds=policy.stale_after_s)
    rows = (
        s.execute(
            select(JobRow)
            .where(JobRow.status == JobStatus.RUNNING.value, JobRow.locked_at < cutoff)
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.locked_by, row.locked_at, row.updated_at = None, None, now
        if row.attempts >= row.max_attempts:
            row.status = JobStatus.FAILED.value
            row.last_error = make_error(ErrorCode.INTERNAL, "worker stopped responding").model_dump(
                mode="json"
            )
        else:
            row.status, row.run_after = JobStatus.QUEUED.value, now
    return len(rows)
