# FILE: apps/api/src/fidp_api/security.py
"""Credential vault: provider keys are Fernet-encrypted at rest and never returned by the API."""

import os
import secrets
from datetime import datetime
from typing import cast

from cryptography.fernet import Fernet, InvalidToken
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.settings import (
    CredentialStatus,
    LlmProvider,
    ProviderCredentialCreate,
    ProviderCredentialView,
)
from pydantic import SecretStr

from .db.models import CredentialRow


def generate_master_key() -> str:
    """A fresh Fernet key, for first-time setup of FIDP_MASTER_KEY."""
    return Fernet.generate_key().decode()


class CredentialVault:
    """Encrypts provider API keys and webhook secrets with a Fernet master key."""

    def __init__(self, master_key: str | None = None):
        key = master_key or os.environ.get("FIDP_MASTER_KEY")
        if not key:
            raise RuntimeError(
                "FIDP_MASTER_KEY is not set (generate one with generate_master_key())"
            )
        self._f = Fernet(key.encode())

    def encrypt(self, secret: SecretStr | str) -> str:
        raw = secret.get_secret_value() if isinstance(secret, SecretStr) else secret
        return self._f.encrypt(raw.encode()).decode()

    def decrypt(self, token: str) -> str:
        try:
            return self._f.decrypt(token.encode()).decode()
        except InvalidToken as e:
            raise ValueError("credential cannot be decrypted (wrong master key?)") from e

    def new_row(
        self, user_id: str, req: ProviderCredentialCreate, now: datetime | None = None
    ) -> CredentialRow:
        key = req.api_key.get_secret_value()
        return CredentialRow(
            credential_id=new_id("cred"),
            user_id=user_id,
            provider=req.provider.value,
            label=req.label,
            encrypted_key=self.encrypt(key),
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


def generate_webhook_secret() -> str:
    """A new webhook signing secret (shown to the user exactly once)."""
    return "whsec_" + secrets.token_urlsafe(24)
