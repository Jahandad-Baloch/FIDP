# File: apps/api/src/fidp_api/routers/bootstrap.py
"""Hydration endpoint for app initialization."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fidp_contracts.catalog import ModelCatalogEntry
from fidp_contracts.common import utcnow
from fidp_contracts.doctypes import DocumentType
from fidp_contracts.settings import (
    HitlPolicy,
    LlmProvider,
    LlmSelection,
    PrivacyPolicy,
    ProviderCredentialView,
    Role,
    UiPreferences,
    UserProfile,
    UserSettings,
)
from fidp_contracts.views import BootstrapResponse, FeatureFlags, UploadLimits
from fidp_core.doctypes import build_descriptor
from fidp_core.pipeline_catalog import DEFAULT_PIPELINES
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import CredentialRow, UserRow, UserSettingsRow
from ..dependencies import get_current_user_id, get_db
from ..settings import get_settings

router = APIRouter(prefix="/api/v1/bootstrap", tags=["bootstrap"])

DEFAULT_MODELS: list[ModelCatalogEntry] = [
    ModelCatalogEntry(
        provider=LlmProvider.OPENAI,
        model="gpt-4o-mini",
        display_name="GPT-4o Mini",
        supports_structured_output=True,
        supports_native_pdf=False,
        local=False,
        max_context_tokens=128000,
        input_cost_per_mtok=0.15,
        output_cost_per_mtok=0.60,
        cached_input_cost_per_mtok=0.075,
    ),
    ModelCatalogEntry(
        provider=LlmProvider.OPENAI,
        model="gpt-4o",
        display_name="GPT-4o",
        supports_structured_output=True,
        supports_native_pdf=False,
        local=False,
        max_context_tokens=128000,
        input_cost_per_mtok=2.50,
        output_cost_per_mtok=10.00,
        cached_input_cost_per_mtok=1.25,
    ),
    ModelCatalogEntry(
        provider=LlmProvider.ANTHROPIC,
        model="claude-3-5-sonnet-20241022",
        display_name="Claude 3.5 Sonnet",
        supports_structured_output=True,
        supports_native_pdf=True,
        local=False,
        max_context_tokens=200000,
        input_cost_per_mtok=3.00,
        output_cost_per_mtok=15.00,
        cached_input_cost_per_mtok=0.30,
    ),
    ModelCatalogEntry(
        provider=LlmProvider.OPENAI_COMPATIBLE,
        model="nvidia/nemotron-3.5-super-vl:free",
        display_name="Nemotron 3.5 Super VL",
        supports_structured_output=True,
        supports_native_pdf=True,
        local=True,
        max_context_tokens=131072,
        input_cost_per_mtok=0.0,
        output_cost_per_mtok=0.0,
    ),
    ModelCatalogEntry(
        provider=LlmProvider.OPENROUTER,
        model="nvidia/nemotron-3.5-super-vl:free",
        display_name="Nemotron 3.5 Super VL",
        supports_structured_output=True,
        supports_native_pdf=True,
        local=False,
        max_context_tokens=200000,
        input_cost_per_mtok=3.00,
        output_cost_per_mtok=15.00,
        cached_input_cost_per_mtok=0.30,
    ),
    ModelCatalogEntry(
        provider=LlmProvider.COHERE,
        model="command-a-03-2025",
        display_name="Cohere Command A (256K)",
        supports_structured_output=True,
        supports_native_pdf=False,
        local=False,
        max_context_tokens=256000,
    ),
    ModelCatalogEntry(
        provider=LlmProvider.COHERE,
        model="command-a-plus-05-2026",
        display_name="Cohere Command A+ (MoE Reasoning & Vision)",
        supports_structured_output=True,
        supports_native_pdf=False,
        local=False,
        max_context_tokens=128000,
    ),
    ModelCatalogEntry(
        provider=LlmProvider.COHERE,
        model="command-a-reasoning-08-2025",
        display_name="Cohere Command A Reasoning (256K)",
        supports_structured_output=False,
        supports_native_pdf=False,
        local=False,
        max_context_tokens=256000,
    ),
    ModelCatalogEntry(
        provider=LlmProvider.COHERE,
        model="command-r7b-12-2024",
        display_name="Cohere Command R7B (Fast)",
        supports_structured_output=False,
        supports_native_pdf=False,
        local=False,
        max_context_tokens=128000,
    ),
]


@router.get("", response_model=BootstrapResponse)
def get_bootstrap(
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
) -> BootstrapResponse:
    mutated = False

    user_row = db.execute(select(UserRow).where(UserRow.user_id == user_id)).scalars().first()
    if not user_row:
        user_row = UserRow(
            user_id=user_id,
            display_name="Admin",
            role=Role.ADMIN.value,
            created_at=utcnow(),
        )
        db.add(user_row)
        db.flush()
        mutated = True

    user_profile = UserProfile(
        user_id=user_row.user_id,
        display_name=user_row.display_name,
        email=user_row.email,
        org_id=user_row.org_id,
        role=Role(user_row.role),
    )

    settings_row = (
        db.execute(select(UserSettingsRow).where(UserSettingsRow.user_id == user_id))
        .scalars()
        .first()
    )
    if not settings_row:
        settings_obj = UserSettings(
            user_id=user_id,
            default_document_type="auto",
            llm=LlmSelection(provider=LlmProvider.OPENAI, model="gpt-4o-mini"),
            hitl=HitlPolicy(),
            privacy=PrivacyPolicy(),
            ui=UiPreferences(),
            updated_at=utcnow(),
        )
        settings_row = UserSettingsRow(
            user_id=user_id,
            default_document_type=settings_obj.default_document_type,
            llm=settings_obj.llm.model_dump(mode="json"),
            hitl=settings_obj.hitl.model_dump(mode="json"),
            privacy=settings_obj.privacy.model_dump(mode="json"),
            ui=settings_obj.ui.model_dump(mode="json"),
            updated_at=utcnow(),
        )
        db.add(settings_row)
        db.flush()
        mutated = True

    # Ensure created user and settings rows are committed to DB
    if mutated:
        db.commit()

    user_settings = UserSettings(
        user_id=settings_row.user_id,
        default_document_type=settings_row.default_document_type,  # type: ignore
        llm=LlmSelection.model_validate(settings_row.llm),
        hitl=HitlPolicy.model_validate(settings_row.hitl),
        privacy=PrivacyPolicy.model_validate(settings_row.privacy or {}),
        ui=UiPreferences.model_validate(settings_row.ui),
        updated_at=settings_row.updated_at,
    )

    cred_rows = (
        db.execute(
            select(CredentialRow)
            .where(CredentialRow.user_id == user_id, CredentialRow.status == "active")
            .order_by(CredentialRow.created_at.desc())
        )
        .scalars()
        .all()
    )
    credentials = [
        ProviderCredentialView(
            credential_id=c.credential_id,
            provider=LlmProvider(c.provider),
            label=c.label,
            last4=c.last4,
            status=c.status,  # type: ignore
            created_at=c.created_at,
        )
        for c in cred_rows
    ]

    doc_types = [
        build_descriptor(DocumentType.BANK_STATEMENT),
        build_descriptor(DocumentType.INVOICE),
    ]

    app_settings = get_settings()

    return BootstrapResponse(
        version="0.1.0",
        user=user_profile,
        settings=user_settings,
        credentials=credentials,
        document_types=doc_types,
        models=DEFAULT_MODELS,
        pipelines=list(DEFAULT_PIPELINES.values()),
        upload_limits=UploadLimits(),
        features=FeatureFlags(
            auth_mode=app_settings.auth_mode,
            sovereign_mode=app_settings.sovereign_mode,
            allowed_llm_hosts=app_settings.allowed_llm_hosts if app_settings.sovereign_mode else [],
        ),
    )
