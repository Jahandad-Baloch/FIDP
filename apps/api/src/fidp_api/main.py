# FILE:apps/api/src/fidp_api/main.py
"""FIDP FastAPI application entrypoint."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fidp_contracts.views import HealthStatus
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .db import SessionLocal, engine, models  # noqa: F401 - registers tables on Base.metadata
from .db.base import Base
from .routers import bootstrap, documents, events, results, runs, settings
from .settings import get_settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("fidp_api")

app_settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Startup and shutdown lifecycle: ensures database tables exist."""
    logger.info("Initializing database schema...")
    try:
        Base.metadata.create_all(bind=engine)
        logger.info("Database schema initialized successfully.")
    except Exception as exc:
        logger.error(f"Failed to initialize database tables: {exc}")

    # Ensure storage directory exists
    app_settings.storage_dir.mkdir(parents=True, exist_ok=True)
    yield
    engine.dispose()


app = FastAPI(
    title="FIDP API",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=app_settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Router registration
app.include_router(documents.router)
app.include_router(results.router)
app.include_router(events.router)
app.include_router(runs.router)
app.include_router(bootstrap.router)
app.include_router(settings.router)
app.include_router(documents.router)
app.include_router(results.router)
app.include_router(events.router)
app.include_router(runs.router)


@app.get("/api/health", response_model=HealthStatus, status_code=status.HTTP_200_OK)
def health_check() -> HealthStatus:
    """Service and database health probe used by Docker and load balancers."""
    db_ok = False
    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
            db_ok = True
    except SQLAlchemyError as exc:
        logger.warning(f"Database health check probe failed: {exc}")

    return HealthStatus(
        status="ok" if db_ok else "degraded",
        version="0.1.0",
        database=db_ok,
        queue_depth=0,
    )
