# File: apps/api/src/fidp_api/worker.py
"""Background worker daemon: processes queue jobs via PostgreSQL SKIP LOCKED."""

import logging
import signal
import time
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from .db import (
    models,  # noqa: F401
    queue,
)
from .db.base import Base
from .settings import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("fidp_worker")

settings = get_settings()
engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

_running = True


def _handle_signal(signum: int, frame: Any) -> None:
    global _running
    logger.info("Termination signal received. Shutting down worker gracefully...")
    _running = False


signal.signal(signal.SIGINT, _handle_signal)
signal.signal(signal.SIGTERM, _handle_signal)


def run_worker() -> None:
    logger.info("FIDP Worker daemon started.")

    # Wait for tables to exist if API hasn't finished startup
    with SessionLocal() as session:
        Base.metadata.create_all(bind=engine)

    worker_id = "worker-1"

    while _running:
        try:
            with SessionLocal() as session:
                # Reclaim abandoned stale jobs
                queue.reclaim_stale(session)
                session.commit()

                # Attempt to claim runnable work
                job = queue.claim(session, worker_id=worker_id)
                session.commit()

                if job:
                    logger.info(f"Claimed job {job.job_id} of kind {job.kind.value}")
                    # Job execution will be connected in Milestone 3
                    queue.complete(session, job_id=job.job_id)
                    session.commit()
                else:
                    time.sleep(settings.worker_poll_interval_s)
        except Exception as exc:
            logger.error(f"Worker iteration error: {exc}")
            time.sleep(2.0)

    logger.info("Worker daemon stopped.")


if __name__ == "__main__":
    run_worker()
