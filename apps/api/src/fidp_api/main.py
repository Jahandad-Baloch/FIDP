# FILE:apps/api/src/fidp_api/main.py
"""FIDP FastAPI application entrypoint."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fidp_contracts.common import utcnow
from fidp_contracts.views import HealthStatus
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from .db import SessionLocal, engine
from .db.base import Base
from .db.models import JobRow, WorkerHeartbeatRow
from .routers import (
    auth,
    bootstrap,
    dashboard,
    documents,
    events,
    exports,
    models,
    results,
    runs,
    settings,
)
from .routers.events import broadcaster
from .settings import get_settings
from .tracing import init_opentelemetry, parse_traceparent, set_trace_context

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("fidp_api")
app_settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    logger.info("Initializing database schema...")
    try:
        Base.metadata.create_all(bind=engine)
        logger.info("Database schema initialized successfully.")
    except Exception as exc:
        logger.error(f"Failed to initialize database tables: {exc}")

    app_settings.storage_dir.mkdir(parents=True, exist_ok=True)
    broadcaster.start(app_settings.database_url)
    init_opentelemetry(app)

    yield

    await broadcaster.stop()
    engine.dispose()


app = FastAPI(
    title="FIDP API",
    version="0.1.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def trace_id_middleware(request: Request, call_next: Any) -> Response:
    """Extracts or generates W3C trace ID and sets X-Trace-ID header on responses."""
    traceparent = request.headers.get("traceparent")
    x_trace_id = request.headers.get("x-trace-id")

    if traceparent:
        trace_id, span_id = parse_traceparent(traceparent)
    elif x_trace_id:
        trace_id, span_id = x_trace_id.strip(), None
    else:
        trace_id, span_id = parse_traceparent(None)

    tokens = set_trace_context(trace_id, span_id)
    try:
        response: Response = await call_next(request)
        response.headers["X-Trace-ID"] = trace_id
        return response
    finally:
        from .tracing import reset_trace_context

        reset_trace_context(tokens)


# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=app_settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Trace-ID", "Content-Disposition"],
)

# Router registration
app.include_router(auth.router)
app.include_router(auth.users_router)
app.include_router(dashboard.router)
app.include_router(documents.router)
app.include_router(results.router)
app.include_router(events.router)
app.include_router(runs.router)
app.include_router(bootstrap.router)
app.include_router(settings.router)
app.include_router(exports.router)
app.include_router(models.router)


@app.get("/api/health", response_model=HealthStatus)
def health_check(response: Response) -> HealthStatus:
    """Service and database health probe used by Docker and load balancers."""
    db_ok = False
    queue_depth = 0
    worker_heartbeat_age_s: float | None = None
    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
            db_ok = True
            depth_result = session.execute(
                select(func.count())
                .select_from(JobRow)
                .where(JobRow.status.in_(["queued", "running"]))
            ).scalar()
            queue_depth = depth_result or 0
            last_seen = session.execute(select(func.max(WorkerHeartbeatRow.last_seen_at))).scalar()
            if last_seen is not None:
                worker_heartbeat_age_s = round(max(0.0, (utcnow() - last_seen).total_seconds()), 2)

    except SQLAlchemyError as exc:
        logger.warning(f"Database health check probe failed: {exc}")

    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthStatus(
        status="ok" if db_ok else "degraded",
        version="0.1.0",
        database=db_ok,
        queue_depth=queue_depth,
        worker_heartbeat_age_s=worker_heartbeat_age_s,
    )


@app.get("/api/health/live", status_code=status.HTTP_200_OK)
def liveness_check() -> dict[str, str]:
    """Process liveness probe."""
    return {"status": "ok"}


@app.get("/api/health/ready", response_model=HealthStatus)
def readiness_check(response: Response) -> HealthStatus:
    """Readiness probe checking downstream database availability."""
    return health_check(response)
