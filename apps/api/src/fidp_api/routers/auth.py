# apps/api/src/fidp_api/routers/auth.py
"""Authentication, session cookies, and admin user management endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fidp_contracts.audit import AuditEventKind
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.errors import ErrorCode, make_error
from fidp_contracts.settings import (
    HitlPolicy,
    LlmProvider,
    LlmSelection,
    PrivacyPolicy,
    Role,
    UiPreferences,
)
from fidp_contracts.views import (
    LoginRequest,
    PasswordChangeRequest,
    TokenResponse,
    UserCreateRequest,
    UserProfile,
    UserUpdateRequest,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.audit import log_audit_event
from ..db.models import UserRow, UserSettingsRow
from ..dependencies import (
    SESSION_COOKIE_NAME,
    get_current_user_profile,
    get_db,
    require_role,
)
from ..security import create_access_token, hash_password, verify_password
from ..settings import get_settings

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
users_router = APIRouter(prefix="/api/v1/users", tags=["users"])


def _row_to_profile(user: UserRow) -> UserProfile:
    return UserProfile(
        user_id=user.user_id,
        display_name=user.display_name,
        email=user.email,
        org_id=user.org_id,
        role=Role(user.role),
        active=user.active,
    )


@router.post("/login", response_model=TokenResponse)
def login(
    req: LoginRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    settings = get_settings()
    email_norm = req.email.strip().lower()
    user = db.execute(select(UserRow).where(UserRow.email == email_norm)).scalars().first()

    if (
        not user
        and settings.auth_mode == "local"
        and email_norm
        in (
            "admin@fidp.internal",
            "operator@fidp.internal",
        )
    ):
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

    if not user.active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=make_error(ErrorCode.FORBIDDEN, "User account is deactivated.").model_dump(
                mode="json"
            ),
        )

    raw_password = req.password.get_secret_value()
    if user.password_hash is not None:
        if not verify_password(raw_password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect email or password.",
                headers={"WWW-Authenticate": "Bearer"},
            )
    elif settings.auth_mode == "token":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password login is not configured for this account.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_profile = _row_to_profile(user)
    log_audit_event(
        db,
        user.user_id,
        AuditEventKind.LOGIN,
        details={"email": user.email},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()

    token, ttl = create_access_token(
        user_id=user.user_id,
        role=Role(user.role),
        org_id=user.org_id,
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=ttl,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=ttl,
        user=user_profile,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    req: PasswordChangeRequest,
    db: Annotated[Session, Depends(get_db)],
    profile: Annotated[UserProfile, Depends(get_current_user_profile)],
) -> None:
    user = db.execute(select(UserRow).where(UserRow.user_id == profile.user_id)).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    if user.password_hash is not None and not verify_password(
        req.current_password.get_secret_value(), user.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect."
        )

    user.password_hash = hash_password(req.new_password.get_secret_value())
    log_audit_event(
        db, profile.user_id, AuditEventKind.SETTINGS_CHANGE, details={"action": "password_changed"}
    )
    db.commit()


@router.get("/me", response_model=UserProfile)
def get_me(
    user: Annotated[UserProfile, Depends(get_current_user_profile)],
) -> UserProfile:
    return user


# ---- Admin User Management (/api/v1/users) ----


@users_router.get("", response_model=list[UserProfile])
def list_users(
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[UserProfile, Depends(require_role(Role.ADMIN))],
) -> list[UserProfile]:
    rows = db.execute(select(UserRow).order_by(UserRow.created_at.asc())).scalars().all()
    return [_row_to_profile(r) for r in rows]


@users_router.post("", response_model=UserProfile, status_code=status.HTTP_201_CREATED)
def create_user(
    req: UserCreateRequest,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[UserProfile, Depends(require_role(Role.ADMIN))],
) -> UserProfile:
    email_norm = req.email.strip().lower()
    existing = db.execute(select(UserRow).where(UserRow.email == email_norm)).scalars().first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=make_error(
                ErrorCode.VALIDATION_ERROR, "A user with this email already exists."
            ).model_dump(mode="json"),
        )

    now = utcnow()
    user_id = new_id("usr")
    row = UserRow(
        user_id=user_id,
        display_name=req.display_name.strip(),
        email=email_norm,
        org_id=req.org_id.strip() if req.org_id else None,
        role=req.role.value,
        password_hash=hash_password(req.password.get_secret_value()),
        active=True,
        created_at=now,
    )
    db.add(row)
    db.flush()

    db.add(
        UserSettingsRow(
            user_id=user_id,
            default_document_type="auto",
            llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-4o-mini").model_dump(
                mode="json"
            ),
            hitl=HitlPolicy().model_dump(mode="json"),
            privacy=PrivacyPolicy().model_dump(mode="json"),
            ui=UiPreferences().model_dump(mode="json"),
            updated_at=now,
        )
    )
    log_audit_event(
        db,
        admin.user_id,
        AuditEventKind.SETTINGS_CHANGE,
        details={"action": "user_created", "target_user_id": user_id, "role": req.role.value},
    )
    db.commit()
    return _row_to_profile(row)


@users_router.patch("/{target_user_id}", response_model=UserProfile)
def update_user(
    target_user_id: str,
    req: UserUpdateRequest,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[UserProfile, Depends(require_role(Role.ADMIN))],
) -> UserProfile:
    row = db.execute(select(UserRow).where(UserRow.user_id == target_user_id)).scalars().first()
    if not row:
        raise HTTPException(status_code=404, detail="User not found.")

    if req.display_name is not None:
        row.display_name = req.display_name.strip()
    if req.role is not None:
        row.role = req.role.value
    if req.active is not None:
        if target_user_id == admin.user_id and not req.active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Administrators cannot deactivate their own active session account.",
            )
        row.active = req.active

    log_audit_event(
        db,
        admin.user_id,
        AuditEventKind.SETTINGS_CHANGE,
        details={"action": "user_updated", "target_user_id": target_user_id},
    )
    db.commit()
    return _row_to_profile(row)
