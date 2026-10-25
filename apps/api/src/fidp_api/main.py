# FILE:apps/api/src/fidp_api/main.py
"""FIDP FastAPI application entrypoint."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fidp_contracts.views import HealthStatus
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from .db import models  # noqa: F401 - ensures all models are registered on Base.metadata
from .db.base import Base
from .settings import get_settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("fidp_api")

settings = get_settings()

# Synchronous database engine and sessionmaker
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup and shutdown lifecycle: ensures database tables exist."""
    logger.info("Initializing database schema...")
    try:
        # Create tables if they do not exist (fulfills Milestone 1 empty stack boot)
        Base.metadata.create_all(bind=engine)
        logger.info("Database schema initialized successfully.")
    except Exception as exc:
        logger.error(f"Failed to initialize database tables: {exc}")

    # Ensure storage directory exists
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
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
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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
