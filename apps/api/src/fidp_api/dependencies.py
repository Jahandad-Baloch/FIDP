# apps/api/src/fidp_api/dependencies.py
"""FastAPI route dependencies."""

import logging
from collections.abc import Callable, Generator
from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fidp_contracts.errors import ErrorCode, make_error
from fidp_contracts.settings import Role, UserProfile
from fidp_contracts.views import TokenClaims
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from fidp_api.db import SessionLocal
from fidp_api.db.models import UserRow
from fidp_api.security import decode_access_token
from fidp_api.settings import get_settings
from fidp_api.storage import LocalStorage, Storage

logger = logging.getLogger("fidp_auth")
bearer_security = HTTPBearer(auto_error=False)
SESSION_COOKIE_NAME = "fidp_session"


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
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_security)] = None,
) -> TokenClaims | None:
    """Validates Bearer token header or HttpOnly `fidp_session` cookie."""
    settings = get_settings()

    raw_token: str | None = None
    if creds and creds.scheme.lower() == "bearer":
        raw_token = creds.credentials
    elif SESSION_COOKIE_NAME in request.cookies:
        raw_token = request.cookies.get(SESSION_COOKIE_NAME)

    if raw_token:
        try:
            return decode_access_token(raw_token)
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


def resolve_user_profile(db: Session, claims: TokenClaims | None) -> UserProfile:
    settings = get_settings()
    user_id = claims.sub if claims else "usr_admin_default"
    row = db.execute(select(UserRow).where(UserRow.user_id == user_id)).scalars().first()

    if not row:
        if settings.auth_mode == "token":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User account does not exist.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return UserProfile(
            user_id=user_id,
            display_name="Administrator",
            role=claims.role if claims else Role.ADMIN,
            org_id=claims.org_id if claims else None,
            active=True,
        )

    if not row.active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=make_error(ErrorCode.FORBIDDEN, "User account is deactivated.").model_dump(
                mode="json"
            ),
        )

    return UserProfile(
        user_id=row.user_id,
        display_name=row.display_name,
        email=row.email,
        org_id=row.org_id,
        role=Role(row.role),
        active=row.active,
    )


def get_current_user_profile(
    db: Annotated[Session, Depends(get_db)],
    claims: Annotated[TokenClaims | None, Depends(get_current_user_claims)] = None,
) -> UserProfile:
    return resolve_user_profile(db, claims)


def get_current_user_id(
    profile: Annotated[UserProfile, Depends(get_current_user_profile)],
) -> str:
    """Resolves authenticated, active user_id."""
    return profile.user_id


def require_role(*roles: Role) -> Callable[..., UserProfile]:
    """Dependency factory enforcing RBAC on endpoints."""
    allowed = set(roles)

    def _check(
        profile: Annotated[UserProfile, Depends(get_current_user_profile)],
    ) -> UserProfile:
        if profile.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=make_error(
                    ErrorCode.FORBIDDEN,
                    f"Role '{profile.role.value}' is not permitted to perform this action.",
                ).model_dump(mode="json"),
            )
        return profile

    return _check


def get_tenant_scope(profile: UserProfile) -> tuple[str, str | None]:
    """Returns (user_id, org_id) for tenant isolation."""
    return profile.user_id, profile.org_id


def tenant_filter(model: Any, user_id: str, org_id: str | None) -> Any:
    """SQLAlchemy filter scoping operational rows to org_id (when set) or personal user_id."""
    if org_id is not None:
        return model.org_id == org_id
    return and_(model.user_id == user_id, model.org_id.is_(None))
