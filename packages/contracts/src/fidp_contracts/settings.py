# FILE: packages/contracts/src/fidp_contracts/settings.py
"""User profile, credential views, and HITL policy contracts."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, SecretStr

from .common import Confidence, Contract, pointer_matches
from .doctypes.base import DocumentTypeChoice

CredentialStatus = Literal["active", "invalid", "revoked"]


class Role(StrEnum):
    ADMIN = "admin"
    REVIEWER = "reviewer"
    VIEWER = "viewer"


class LlmProvider(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GOOGLE = "google"
    OPENAI_COMPATIBLE = "openai_compatible"  # Ollama, vLLM, LM Studio, ...
    OPENROUTER = "openrouter"  # OpenRouter AI gateway


class UserProfile(Contract):
    user_id: str
    display_name: str
    email: str | None = None
    org_id: str | None = None
    role: Role = Role.ADMIN  # local single-user mode defaults to admin


class LlmSelection(Contract):
    provider: LlmProvider
    model: str
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    base_url: str | None = None  # only for openai_compatible
    credential_id: str | None = None  # reference, never the key itself


class HitlPolicy(Contract):
    """Human-in-the-loop policy. Evaluated both server-side and (mirrored) in the client."""

    confidence_threshold: Confidence = 0.85
    per_field_thresholds: dict[str, Confidence] = {}  # pointer pattern -> threshold
    always_review: list[str] = []  # pointer patterns, e.g. "/closing_balance"
    review_unlinked: bool = True
    review_ambiguous: bool = True
    review_fuzzy: bool = False
    review_failed_checks: bool = True
    auto_approve_when_clean: bool = False

    def threshold_for(self, pointer: str) -> float:
        for pat, thr in self.per_field_thresholds.items():
            if pointer_matches(pat, pointer):
                return thr
        return self.confidence_threshold

    def is_always_review(self, pointer: str) -> bool:
        return any(pointer_matches(p, pointer) for p in self.always_review)


class UiPreferences(Contract):
    theme: Literal["system", "light", "dark"] = "system"
    density: Literal["comfortable", "compact"] = "comfortable"
    show_confidence_badges: bool = True
    highlight_opacity: float = Field(default=0.35, ge=0.05, le=1.0)


class UserSettings(Contract):
    user_id: str
    default_document_type: DocumentTypeChoice = "auto"
    llm: LlmSelection
    hitl: HitlPolicy = HitlPolicy()
    ui: UiPreferences = UiPreferences()
    updated_at: datetime | None = None


class UserSettingsPatch(Contract):
    default_document_type: DocumentTypeChoice | None = None
    llm: LlmSelection | None = None
    hitl: HitlPolicy | None = None
    ui: UiPreferences | None = None


class ProviderCredentialView(Contract):
    """What the API returns. The raw key is never readable after creation."""

    credential_id: str
    provider: LlmProvider
    label: str
    last4: str = Field(min_length=0, max_length=4)
    status: CredentialStatus = "active"
    created_at: datetime


class ProviderCredentialCreate(Contract):
    provider: LlmProvider
    label: str
    api_key: SecretStr  # write-only
