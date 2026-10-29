# File: apps/api/src/fidp_api/dependencies.py
"""FastAPI route dependencies."""

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy.orm import Session

from fidp_api.db import SessionLocal
from fidp_api.settings import get_settings
from fidp_api.storage import LocalStorage, Storage


@lru_cache
def _get_storage_instance() -> Storage:
    settings = get_settings()
    return LocalStorage(settings.storage_dir)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_storage() -> Storage:
    return _get_storage_instance()


def get_current_user_id() -> str:
    # Single-user local mode default user
    return "usr_admin_default"
