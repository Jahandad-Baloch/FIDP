# File: apps/api/src/fidp_api/db/queue.py
"""Postgres-backed job queue: SELECT ... FOR UPDATE SKIP LOCKED,
retries with backoff, stale-lock recovery.
Synchronous Session API (workers are plain processes; FastAPI calls it from a threadpool)."""

from datetime import datetime, timedelta
from typing import Any, cast

from fidp_contracts.common import ApiError, new_id, utcnow
from fidp_contracts.errors import ErrorCode, make_error
from fidp_contracts.pipeline.jobs import Job, JobKind, JobPayload, JobStatus, RetryPolicy
from sqlalchemy import CursorResult, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .mapping import job_from_row, job_to_row
from .models import JobRow

DEFAULT_LEASE_DURATION_S = 60.0


def enqueue(
    s: Session,
    payload: JobPayload,
    *,
    priority: int = 0,
    run_after: datetime | None = None,
    idempotency_key: str | None = None,
    policy: RetryPolicy | None = None,
    now: datetime | None = None,
) -> Job[JobPayload]:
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


def _get(s: Session, job_id: str) -> JobRow:
    return (
        s.execute(select(JobRow).where(JobRow.job_id == job_id).with_for_update()).scalars().one()
    )


def reschedule(
    s: Session,
    job_id: str,
    run_after: datetime,
    worker_id: str,
    fence_token: int,
    now: datetime | None = None,
) -> Job[JobPayload]:
    """Return a polling job cleanly to QUEUED for a future run_after without counting as a retry failure."""
    ts = now or utcnow()
    row = _get(s, job_id)
    if row.locked_by != worker_id:
        raise RuntimeError(f"Cannot reschedule job {job_id}: lease was lost to {row.locked_by}")
    if row.fence_token != fence_token:
        raise RuntimeError(
            f"Cannot reschedule job {job_id}: fence token mismatch (expected {fence_token}, got {row.fence_token})"
        )

    row.status = JobStatus.QUEUED.value
    row.locked_by = None
    row.locked_at = None
    row.run_after = run_after
    # Undo claim()'s attempt increment so healthy polling cycles never exhaust max_attempts
    row.attempts = max(0, row.attempts - 1)
    row.updated_at = ts
    s.flush()
    return job_from_row(row)


def claim(
    s: Session,
    worker_id: str,
    *,
    kinds: list[JobKind] | None = None,
    lease_duration_s: float = DEFAULT_LEASE_DURATION_S,
    now: datetime | None = None,
) -> Job[JobPayload] | None:
    now = now or utcnow()
    stale_cutoff = now - timedelta(seconds=lease_duration_s)

    runnable_condition = or_(
        JobRow.status == JobStatus.QUEUED.value,
        (
            (JobRow.status == JobStatus.RUNNING.value)
            & (JobRow.locked_at < stale_cutoff)
            & (JobRow.attempts < JobRow.max_attempts)
        ),
    )

    if s.bind and s.bind.dialect.name == "sqlite":
        for _ in range(50):
            q = (
                select(JobRow)
                .where(runnable_condition, JobRow.run_after <= now)
                .order_by(
                    JobRow.priority.desc(),
                    JobRow.run_after.asc(),
                    JobRow.created_at.asc(),
                    JobRow.job_id.asc(),
                )
                .limit(1)
            )
            if kinds:
                q = q.where(JobRow.kind.in_([k.value for k in kinds]))

            row = s.execute(q).scalars().first()
            if row is None:
                return None

            old_fence = row.fence_token or 0
            res = cast(
                CursorResult[Any],
                s.execute(
                    update(JobRow)
                    .where(
                        JobRow.job_id == row.job_id,
                        JobRow.fence_token == old_fence,
                        runnable_condition,
                    )
                    .values(
                        status=JobStatus.RUNNING.value,
                        attempts=JobRow.attempts + 1,
                        locked_by=worker_id,
                        locked_at=now,
                        fence_token=old_fence + 1,
                        updated_at=now,
                    )
                ),
            )
            if res.rowcount == 1:
                s.expire(row)
                refreshed = (
                    s.execute(select(JobRow).where(JobRow.job_id == row.job_id)).scalars().one()
                )
                return job_from_row(refreshed)

            # Lost the CAS race to another thread: clear stale read snapshot and retry
            s.rollback()
        return None

    q = (
        select(JobRow)
        .where(runnable_condition, JobRow.run_after <= now)
        .order_by(
            JobRow.priority.desc(),
            JobRow.run_after.asc(),
            JobRow.created_at.asc(),
            JobRow.job_id.asc(),
        )
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if kinds:
        q = q.where(JobRow.kind.in_([k.value for k in kinds]))

    row = s.execute(q).scalars().first()
    if row is None:
        return None

    # Increment fence_token upon claim
    row.status = JobStatus.RUNNING.value
    row.attempts = row.attempts + 1
    row.locked_by = worker_id
    row.locked_at = now
    row.fence_token = (row.fence_token or 0) + 1
    row.updated_at = now

    s.flush()
    return job_from_row(row)


def heartbeat(
    s: Session,
    job_id: str,
    worker_id: str,
    fence_token: int | None = None,
    now: datetime | None = None,
) -> bool:
    """Updates locked_at on claimed job; fails if worker lease or fence token expired."""
    row = (
        s.execute(select(JobRow).where(JobRow.job_id == job_id).with_for_update()).scalars().first()
    )
    if not row or row.status != JobStatus.RUNNING.value or row.locked_by != worker_id:
        return False

    # Reject heartbeat if fence token has been superseded
    if fence_token is not None and row.fence_token != fence_token:
        return False

    row.locked_at = now or utcnow()
    row.updated_at = now or utcnow()
    s.flush()
    return True


def complete(
    s: Session,
    job_id: str,
    worker_id: str | None = None,
    fence_token: int | None = None,
    now: datetime | None = None,
) -> Job[JobPayload]:
    """Marks job complete with lease guard to prevent delayed workers from overwriting reassigned jobs."""
    row = _get(s, job_id)

    # Guard against split-brain completion of stolen/reclaimed jobs
    if worker_id is not None and row.locked_by != worker_id:
        raise RuntimeError(
            f"Cannot complete job {job_id}: lease was lost to another worker (current lock: {row.locked_by})"
        )
    if fence_token is not None and row.fence_token != fence_token:
        raise RuntimeError(
            f"Cannot complete job {job_id}: fence token mismatch (expected {fence_token}, got {row.fence_token})"
        )

    row.status = JobStatus.SUCCEEDED.value
    row.locked_by = None
    row.locked_at = None
    row.updated_at = now or utcnow()
    s.flush()
    return job_from_row(row)


def reclaim_stale(
    s: Session,
    *,
    policy: RetryPolicy | None = None,
    lease_duration_s: float | None = None,
    now: datetime | None = None,
    limit: int = 50,
) -> int:
    """Recover jobs whose worker died. Increments fence_token to fence out the zombie worker."""
    now = now or utcnow()
    stale_s = (
        lease_duration_s
        if lease_duration_s is not None
        else (policy.stale_after_s if policy else DEFAULT_LEASE_DURATION_S)
    )
    stale_cutoff = now - timedelta(seconds=stale_s)

    # Added query limit to prevent massive batch lock contention
    rows = (
        s.execute(
            select(JobRow)
            .where(JobRow.status == JobStatus.RUNNING.value, JobRow.locked_at < stale_cutoff)
            .order_by(JobRow.locked_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )

    for row in rows:
        # Invalidate fence_token so late heartbeats/completions fail
        row.fence_token = (row.fence_token or 0) + 1
        row.locked_by = None
        row.locked_at = None
        row.updated_at = now

        if row.attempts >= row.max_attempts:
            row.status = JobStatus.FAILED.value
            timeout_error = make_error(
                ErrorCode.INTERNAL,
                message=f"Job lease expired; worker unresponsive after {row.attempts} attempts",
                details={"reason": "worker_timeout", "attempts": row.attempts},
            )
            row.last_error = timeout_error.model_dump(mode="json")
        else:
            row.status = JobStatus.QUEUED.value
            row.run_after = now

    s.flush()
    return len(rows)


def fail(
    s: Session,
    job_id: str,
    error: ApiError,
    *,
    policy: RetryPolicy | None = None,
    now: datetime | None = None,
) -> Job[JobPayload]:
    """Retry with exponential backoff when the error is retryable and attempts remain; otherwise fail."""
    now, policy = now or utcnow(), policy or RetryPolicy()
    row = _get(s, job_id)
    row.last_error = error.model_dump(mode="json")
    row.locked_by = None
    row.locked_at = None
    row.updated_at = now

    if error.retryable and row.attempts < row.max_attempts:
        row.status = JobStatus.QUEUED.value
        row.run_after = now + timedelta(seconds=policy.delay_for(row.attempts))
    else:
        row.status = JobStatus.FAILED.value

    s.flush()
    return job_from_row(row)


def cancel(s: Session, job_id: str, now: datetime | None = None) -> bool:
    row = _get(s, job_id)
    if row.status in (JobStatus.SUCCEEDED.value, JobStatus.FAILED.value, JobStatus.CANCELLED.value):
        return False
    row.status = JobStatus.CANCELLED.value
    row.locked_by = None
    row.locked_at = None
    row.updated_at = now or utcnow()
    s.flush()
    return True
