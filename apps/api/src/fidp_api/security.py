# FILE: apps/api/src/fidp_api/security.py
"""Credential vault: provider keys are Fernet-encrypted at rest and never returned by the API."""

import os
import secrets
from datetime import datetime
from typing import Any, cast

from cryptography.fernet import Fernet
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.settings import (
    CredentialStatus,
    LlmProvider,
    ProviderCredentialCreate,
    ProviderCredentialView,
)
from pydantic import SecretStr
from sqlalchemy import select

from .db.models import CredentialRow
from .settings import get_settings


def generate_master_key() -> str:
    """A fresh Fernet key, for first-time setup of FIDP_MASTER_KEY."""
    return Fernet.generate_key().decode()


def generate_webhook_secret() -> str:
    """A new webhook signing secret (shown to the user exactly once)."""
    return "whsec_" + secrets.token_urlsafe(24)


class CredentialVault:
    """Manages encryption and ephemeral decryption of provider API keys."""

    def __init__(self, master_key: SecretStr | str | None = None) -> None:
        if master_key is None:
            settings_key = get_settings().master_key
            if settings_key is not None:
                key_str = settings_key.get_secret_value()
            else:
                key_str = os.environ.get("FIDP_MASTER_KEY", "")
        elif isinstance(master_key, SecretStr):
            key_str = master_key.get_secret_value()
        else:
            key_str = master_key

        if not key_str:
            # Fallback ephemeral key for local development
            key_str = Fernet.generate_key().decode()

        self._fernet = Fernet(key_str.encode() if isinstance(key_str, str) else key_str)

    def encrypt_key(self, api_key: str | SecretStr) -> tuple[str, str]:
        """Encrypts a raw API key and returns (encrypted_token, last4)."""
        raw = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        raw_clean = raw.strip()
        last4 = raw_clean[-4:] if len(raw_clean) >= 4 else raw_clean
        encrypted = self._fernet.encrypt(raw_clean.encode()).decode()
        return encrypted, last4

    def decrypt_key(self, encrypted_token: str) -> SecretStr:
        """Decrypts a token into a SecretStr."""
        decrypted_bytes = self._fernet.decrypt(encrypted_token.encode())
        return SecretStr(decrypted_bytes.decode())

    def new_row(
        self, user_id: str, req: ProviderCredentialCreate, now: datetime | None = None
    ) -> CredentialRow:
        key = req.api_key.get_secret_value()
        return CredentialRow(
            credential_id=new_id("cred"),
            user_id=user_id,
            provider=req.provider.value,
            label=req.label,
            encrypted_key=self.encrypt_key(key),
            last4=key[-4:],
            status="active",
            created_at=now or utcnow(),
        )


def credential_view(row: CredentialRow) -> ProviderCredentialView:
    return ProviderCredentialView(
        credential_id=row.credential_id,
        provider=LlmProvider(row.provider),
        label=row.label,
        last4=row.last4,
        status=cast(CredentialStatus, row.status),
        created_at=row.created_at,
    )


def resolve_api_key(session: Any, credential_id: str | None, user_id: str) -> SecretStr | None:
    """Resolves and decrypts the provider credential for a user."""
    if not credential_id:
        return None

    row = (
        session.execute(
            select(CredentialRow).where(
                CredentialRow.credential_id == credential_id,
                CredentialRow.user_id == user_id,
                CredentialRow.status == "active",
            )
        )
        .scalars()
        .first()
    )

    if not row:
        return None

    vault = CredentialVault()
    return vault.decrypt_key(row.encrypted_key)
