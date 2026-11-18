# FILE: apps/api/src/fidp_api/security.py
"""Credential vault: provider keys are Fernet-encrypted at rest and never returned by the API."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime
from functools import lru_cache
from typing import Any, cast

from cryptography.fernet import Fernet, InvalidToken
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.errors import ProviderErrorKind
from fidp_contracts.settings import (
    CredentialStatus,
    LlmProvider,
    ProviderCredentialCreate,
    ProviderCredentialView,
    Role,
)
from fidp_contracts.views import TokenClaims
from pydantic import SecretStr
from sqlalchemy import select

from fidp_api.providers.base import ProviderCallError

from .db.models import CredentialRow
from .settings import DEV_DEFAULT_MASTER_KEY, get_settings

_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def hash_password(password: str) -> str:
    """Hash a plaintext password using stdlib scrypt with a 16-byte random salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    hash_b64 = base64.b64encode(digest).decode("ascii")
    return f"scrypt${salt_b64}${hash_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification against a stored scrypt$salt$hash string."""
    try:
        scheme, salt_b64, hash_b64 = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(hash_b64.encode("ascii"))
    except Exception:
        return False

    actual = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=len(expected),
    )
    return hmac.compare_digest(actual, expected)


def generate_master_key() -> str:
    """A fresh Fernet key, for first-time setup of FIDP_MASTER_KEY."""
    return Fernet.generate_key().decode()


def generate_webhook_secret() -> str:
    """A new webhook signing secret (shown to the user exactly once)."""
    return "whsec_" + secrets.token_urlsafe(24)


class CredentialVault:
    def __init__(self, master_key: SecretStr | str | None = None) -> None:
        if master_key is None:
            app_settings = get_settings()
            settings_key = app_settings.master_key
            if settings_key is not None:
                key_str = settings_key.get_secret_value()
            else:
                key_str = os.environ.get("FIDP_MASTER_KEY", DEV_DEFAULT_MASTER_KEY)
            if app_settings.auth_mode == "token" and key_str == DEV_DEFAULT_MASTER_KEY:
                raise ValueError(
                    "Refusing to initialize CredentialVault with DEV_DEFAULT_MASTER_KEY in token mode."
                )
        elif isinstance(master_key, SecretStr):
            key_str = master_key.get_secret_value()
        else:
            key_str = master_key or DEV_DEFAULT_MASTER_KEY

        try:
            self._fernet = Fernet(key_str.encode("utf-8") if isinstance(key_str, str) else key_str)
        except Exception as exc:
            raise ValueError(
                f"Invalid FIDP_MASTER_KEY. Must be a 32 url-safe base64-encoded bytes string: {exc}"
            ) from exc

    def decrypt_key(self, encrypted_token: str) -> SecretStr:
        try:
            decrypted_bytes = self._fernet.decrypt(encrypted_token.encode("utf-8"))
            return SecretStr(decrypted_bytes.decode("utf-8"))
        except InvalidToken:
            raise ProviderCallError(
                ProviderErrorKind.AUTH,
                "Failed to decrypt provider API key. Master encryption key has changed or token is corrupted.",
            ) from None

    def encrypt_key(self, api_key: str | SecretStr) -> tuple[str, str]:
        """Encrypts a raw API key and returns (encrypted_token, last4)."""
        raw = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        raw_clean = raw.strip()
        last4 = raw_clean[-4:] if len(raw_clean) >= 4 else raw_clean
        encrypted = self._fernet.encrypt(raw_clean.encode("utf-8")).decode("utf-8")
        return encrypted, last4

    def new_row(
        self, user_id: str, req: ProviderCredentialCreate, now: datetime | None = None
    ) -> CredentialRow:
        key = req.api_key.get_secret_value()
        encrypted_token, last4 = self.encrypt_key(key)
        return CredentialRow(
            credential_id=new_id("cred"),
            user_id=user_id,
            provider=req.provider.value,
            label=req.label,
            encrypted_key=encrypted_token,
            last4=last4,
            status="active",
            created_at=now or utcnow(),
        )


@lru_cache
def get_vault() -> CredentialVault:
    return CredentialVault()


def resolve_api_key(
    session: Any,
    credential_id: str | None,
    user_id: str,
    expected_provider: LlmProvider | str | None = None,
    org_id: str | None = None,
) -> SecretStr | None:
    if not credential_id:
        return None

    from sqlalchemy import and_, or_

    tenant_cond = (
        or_(
            CredentialRow.org_id == org_id,
            and_(CredentialRow.org_id.is_(None), CredentialRow.user_id == user_id),
        )
        if org_id is not None
        else and_(CredentialRow.org_id.is_(None), CredentialRow.user_id == user_id)
    )
    row = (
        session.execute(
            select(CredentialRow).where(
                CredentialRow.credential_id == credential_id,
                tenant_cond,
                CredentialRow.status == "active",
            )
        )
        .scalars()
        .first()
    )

    if not row:
        return None

    if expected_provider is not None:
        expected_val = (
            expected_provider.value
            if isinstance(expected_provider, LlmProvider)
            else str(expected_provider)
        )
        if row.provider != expected_val:
            raise ProviderCallError(
                ProviderErrorKind.AUTH,
                f"Credential '{row.label}' ({row.credential_id}) belongs to provider '{row.provider}', "
                f"which cannot be used for provider '{expected_val}'. Please select a matching credential.",
            )

    vault = get_vault()
    return vault.decrypt_key(row.encrypted_key)


def credential_view(row: CredentialRow) -> ProviderCredentialView:
    return ProviderCredentialView(
        credential_id=row.credential_id,
        provider=LlmProvider(row.provider),
        label=row.label,
        last4=row.last4,
        status=cast(CredentialStatus, row.status),
        created_at=row.created_at,
    )


def _b64_url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def _b64_url_decode(s: str) -> bytes:
    padding = "=" * (4 - (len(s) % 4)) if len(s) % 4 != 0 else ""
    return base64.urlsafe_b64decode(s + padding)


def create_access_token(
    user_id: str,
    role: Role = Role.ADMIN,
    org_id: str | None = None,
    expires_in_s: int | None = None,
) -> tuple[str, int]:
    """Mints an RFC 7519 HMAC-SHA256 JWT access token."""
    settings = get_settings()
    secret = (
        settings.jwt_secret.get_secret_value() if settings.jwt_secret else DEV_DEFAULT_MASTER_KEY
    )
    ttl = expires_in_s or settings.jwt_ttl_s
    now = int(time.time())
    exp = now + ttl

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user_id,
        "role": role.value if isinstance(role, Role) else role,
        "org_id": org_id,
        "iat": now,
        "exp": exp,
    }

    encoded_header = _b64_url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    encoded_payload = _b64_url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{encoded_header}.{encoded_payload}".encode()

    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    encoded_signature = _b64_url_encode(signature)

    token = f"{encoded_header}.{encoded_payload}.{encoded_signature}"
    return token, ttl


def decode_access_token(token: str) -> TokenClaims:
    """Validates signature, expiration, and claims of an incoming JWT token."""
    settings = get_settings()
    secret = (
        settings.jwt_secret.get_secret_value() if settings.jwt_secret else DEV_DEFAULT_MASTER_KEY
    )

    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid JWT token format")

    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode()

    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    actual_sig = _b64_url_decode(sig_b64)

    if not hmac.compare_digest(expected_sig, actual_sig):
        raise ValueError("Invalid JWT signature")

    payload_data = json.loads(_b64_url_decode(payload_b64).decode("utf-8"))
    now = int(time.time())

    if payload_data.get("exp", 0) < now:
        raise ValueError("JWT token has expired")

    return TokenClaims(
        sub=payload_data["sub"],
        role=Role(payload_data.get("role", "admin")),
        org_id=payload_data.get("org_id"),
        iat=payload_data.get("iat", now),
        exp=payload_data.get("exp", now),
    )
