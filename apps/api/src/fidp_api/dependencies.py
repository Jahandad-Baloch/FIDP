# apps/api/src/fidp_api/dependencies.py
"""FastAPI route dependencies."""

import logging
from collections.abc import Generator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fidp_contracts.settings import Role
from fidp_contracts.views import TokenClaims, UserProfile
from sqlalchemy import select
from sqlalchemy.orm import Session

from fidp_api.db import SessionLocal
from fidp_api.db.models import UserRow
from fidp_api.security import decode_access_token
from fidp_api.settings import get_settings
from fidp_api.storage import LocalStorage, Storage

logger = logging.getLogger("fidp_auth")
bearer_security = HTTPBearer(auto_error=False)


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


def get_current_user_claims(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_security)] = None,
) -> TokenClaims | None:
    """Validates Bearer token header against FIDP_JWT_SECRET."""
    settings = get_settings()

    if creds and creds.scheme.lower() == "bearer":
        try:
            return decode_access_token(creds.credentials)
        except Exception as exc:
            if settings.auth_mode == "token":
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"Invalid authentication token: {exc}",
                    headers={"WWW-Authenticate": "Bearer"},
                ) from exc
            logger.debug(f"Optional token decode failed in local mode: {exc}")

    if settings.auth_mode == "token":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return None


def get_current_user_id(
    claims: Annotated[TokenClaims | None, Depends(get_current_user_claims)] = None,
) -> str:
    """Resolves authenticated user_id; defaults to usr_admin_default in local dev mode."""
    if claims:
        return claims.sub
    return "usr_admin_default"


def get_current_user_profile(
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> UserProfile:
    row = db.execute(select(UserRow).where(UserRow.user_id == user_id)).scalars().first()
    if not row:
        return UserProfile(
            user_id=user_id,
            display_name="Administrator",
            role=Role.ADMIN,
        )
    return UserProfile(
        user_id=row.user_id,
        display_name=row.display_name,
        email=row.email,
        org_id=row.org_id,
        role=Role(row.role),
    )
