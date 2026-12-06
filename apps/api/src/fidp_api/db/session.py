# File: apps/api/src/fidp_api/db/session.py
"""Database engine and session factory."""

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import sessionmaker

from fidp_api.settings import get_settings

settings = get_settings()


def create_db_engine() -> Engine:
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
    )


engine = create_db_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
