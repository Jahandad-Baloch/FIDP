# File: apps/api/src/fidp_api/routers/settings.py
"""Settings and provider credentials router with Fernet-at-rest encryption."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.doctypes import DocumentType, DocumentTypeChoice
from fidp_contracts.settings import (
    HitlPolicy,
    LlmProvider,
    LlmSelection,
    PrivacyPolicy,
    ProviderCredentialCreate,
    ProviderCredentialView,
    UiPreferences,
    UserSettings,
    UserSettingsPatch,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import CredentialRow, UserSettingsRow
from ..dependencies import get_current_user_id, get_db
from ..security import get_vault

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


def _to_doc_type_choice(val: str | None) -> DocumentTypeChoice:
    """Type-safe conversion from ORM string to DocumentTypeChoice union."""
    if not val or val == "auto":
        return "auto"
    try:
        return DocumentType(val)
    except ValueError:
        return "auto"


@router.get("", response_model=UserSettings)
def get_user_settings(
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> UserSettings:
    row = (
        db.execute(select(UserSettingsRow).where(UserSettingsRow.user_id == user_id))
        .scalars()
        .first()
    )
    if not row:
        default_settings = UserSettings(
            user_id=user_id,
            default_document_type="auto",
            llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-4o-mini"),
            hitl=HitlPolicy(),
            privacy=PrivacyPolicy(),
            ui=UiPreferences(),
            updated_at=utcnow(),
        )
        row = UserSettingsRow(
            user_id=user_id,
            default_document_type=default_settings.default_document_type,
            llm=default_settings.llm.model_dump(mode="json"),
            hitl=default_settings.hitl.model_dump(mode="json"),
            privacy=default_settings.privacy.model_dump(mode="json"),
            ui=default_settings.ui.model_dump(mode="json"),
            updated_at=utcnow(),
        )
        db.add(row)
        db.commit()

    return UserSettings(
        user_id=row.user_id,
        default_document_type=_to_doc_type_choice(row.default_document_type),
        llm=LlmSelection.model_validate(row.llm),
        hitl=HitlPolicy.model_validate(row.hitl),
        privacy=PrivacyPolicy.model_validate(row.privacy),
        ui=UiPreferences.model_validate(row.ui),
        updated_at=row.updated_at,
    )


@router.patch("", response_model=UserSettings)
def patch_user_settings(
    patch: UserSettingsPatch,
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> UserSettings:
    row = (
        db.execute(select(UserSettingsRow).where(UserSettingsRow.user_id == user_id))
        .scalars()
        .first()
    )
    if not row:
        row = UserSettingsRow(
            user_id=user_id,
            default_document_type="auto",
            llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-4o-mini").model_dump(
                mode="json"
            ),
            hitl=HitlPolicy().model_dump(mode="json"),
            privacy=PrivacyPolicy().model_dump(mode="json"),
            ui=UiPreferences().model_dump(mode="json"),
            updated_at=utcnow(),
        )
        db.add(row)

    if patch.default_document_type is not None:
        row.default_document_type = (
            patch.default_document_type.value
            if isinstance(patch.default_document_type, DocumentType)
            else str(patch.default_document_type)
        )
    if patch.llm is not None:
        row.llm = patch.llm.model_dump(mode="json")
    if patch.hitl is not None:
        row.hitl = patch.hitl.model_dump(mode="json")
    if patch.privacy is not None:
        row.privacy = patch.privacy.model_dump(mode="json")
    if patch.ui is not None:
        row.ui = patch.ui.model_dump(mode="json")

    row.updated_at = utcnow()
    db.commit()

    return UserSettings(
        user_id=row.user_id,
        default_document_type=_to_doc_type_choice(row.default_document_type),
        llm=LlmSelection.model_validate(row.llm),
        hitl=HitlPolicy.model_validate(row.hitl),
        privacy=PrivacyPolicy.model_validate(row.privacy),
        ui=UiPreferences.model_validate(row.ui),
        updated_at=row.updated_at,
    )


@router.get("/credentials", response_model=list[ProviderCredentialView])
def get_credentials(
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> list[ProviderCredentialView]:
    rows = (
        db.execute(
            select(CredentialRow)
            .where(CredentialRow.user_id == user_id, CredentialRow.status == "active")
            .order_by(CredentialRow.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [
        ProviderCredentialView(
            credential_id=r.credential_id,
            provider=LlmProvider(r.provider),
            label=r.label,
            last4=r.last4,
            status=r.status,  # type: ignore
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post(
    "/credentials", response_model=ProviderCredentialView, status_code=status.HTTP_201_CREATED
)
def create_credential(
    body: ProviderCredentialCreate,
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> ProviderCredentialView:
    encrypted_key, last4 = get_vault().encrypt_key(body.api_key)
    cred_id = new_id("cred")
    now = utcnow()

    row = CredentialRow(
        credential_id=cred_id,
        user_id=user_id,
        provider=body.provider.value,
        label=body.label,
        encrypted_key=encrypted_key,
        last4=last4,
        status="active",
        created_at=now,
    )
    db.add(row)
    db.commit()

    return ProviderCredentialView(
        credential_id=cred_id,
        provider=body.provider,
        label=body.label,
        last4=last4,
        status="active",
        created_at=now,
    )


@router.delete("/credentials/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_credential(
    credential_id: str,
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> None:
    row = (
        db.execute(
            select(CredentialRow).where(
                CredentialRow.credential_id == credential_id,
                CredentialRow.user_id == user_id,
            )
        )
        .scalars()
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Credential not found.")

    row.status = "revoked"
    db.commit()
