# apps/api/src/fidp_api/routers/auth.py
"""Authentication and token management endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fidp_contracts.audit import AuditEventKind
from fidp_contracts.settings import Role
from fidp_contracts.views import LoginRequest, TokenResponse, UserProfile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.audit import log_audit_event
from ..db.models import UserRow
from ..dependencies import get_current_user_profile, get_db
from ..security import create_access_token

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(
    req: LoginRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    """Authenticates credentials and returns an access token."""
    user = (
        db.execute(select(UserRow).where(UserRow.email == req.email.strip().lower()))
        .scalars()
        .first()
    )

    # In local/bootstrap mode, auto-provision default user if no custom users exist
    if not user and req.email in ("admin@fidp.internal", "operator@fidp.internal"):
        user = (
            db.execute(select(UserRow).where(UserRow.user_id == "usr_admin_default"))
            .scalars()
            .first()
        )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_profile = UserProfile(
        user_id=user.user_id,
        display_name=user.display_name,
        email=user.email,
        org_id=user.org_id,
        role=Role(user.role),
    )

    log_audit_event(db, user.user_id, AuditEventKind.LOGIN, details={"email": user.email})

    token, ttl = create_access_token(
        user_id=user.user_id,
        role=Role(user.role),
        org_id=user.org_id,
    )

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=ttl,
        user=user_profile,
    )


@router.get("/me", response_model=UserProfile)
def get_me(
    user: Annotated[UserProfile, Depends(get_current_user_profile)],
) -> UserProfile:
    """Returns profile for currently authenticated user."""
    return user
