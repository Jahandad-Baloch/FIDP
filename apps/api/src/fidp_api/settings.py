# apps/api/src/fidp_api/settings.py
"""Central application settings and environment configuration."""

from __future__ import annotations

import json
import socket
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Deployment settings. Per-user preferences live in `UserSettings`, not here."""

    model_config = SettingsConfigDict(
        env_prefix="FIDP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database
    database_url: str = "postgresql+psycopg://fidp:fidp_secure_dev_password@postgres:5432/fidp"

    # Storage
    storage_dir: Path = Path("./data/artifacts")

    # Security & Encryption
    master_key: SecretStr | None = None
    auth_mode: Literal["local", "token"] = "local"
    jwt_secret: SecretStr | None = None
    jwt_ttl_s: int = Field(default=3600, ge=60)

    # CORS
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://localhost:80",
        "http://localhost",
    ]

    # Worker & Work Queue Tuning
    worker_poll_interval_s: float = Field(default=1.0, ge=0.1)
    worker_heartbeat_interval_s: float = Field(default=15.0, ge=1.0)
    worker_lease_duration_s: float = Field(default=60.0, ge=5.0)
    webhook_failure_limit: int = Field(default=10, ge=1)

    # Observability & OpenTelemetry
    otel_endpoint: str | None = None
    otel_service_name: str = "fidp-api"
    otel_sample_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @property
    def is_otel_enabled(self) -> bool:
        return bool(self.otel_endpoint and self.otel_endpoint.strip())

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, v: Any) -> list[str]:
        """Support both JSON arrays and comma-separated strings in .env."""
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("[") and v.endswith("]"):
                try:
                    return json.loads(v)
                except Exception:
                    pass
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        if isinstance(v, list):
            return v
        return ["http://localhost:5173", "http://localhost:80", "http://localhost"]

    @field_validator("database_url", mode="after")
    @classmethod
    def _fallback_host_if_local(cls, v: str) -> str:
        """If '@postgres' cannot be resolved via DNS (i.e. running on host), route to localhost."""
        if "@postgres:" in v or "@postgres/" in v:
            try:
                # Fast DNS probe: is the container hostname 'postgres' resolvable?
                socket.gethostbyname("postgres")
            except (socket.gaierror, OSError):
                # Unresolvable on host machine: redirect to localhost port-mapped container
                return v.replace("@postgres:", "@localhost:").replace("@postgres/", "@localhost/")
        return v

    @field_validator("storage_dir", mode="after")
    @classmethod
    def _resolve_storage_dir(cls, v: Path) -> Path:
        """Resolve storage root cleanly, testing write access before falling back."""
        # 1. If absolute path is specified (e.g. /data/artifacts)
        if v.is_absolute():
            try:
                v.mkdir(parents=True, exist_ok=True)
                test_file = v / ".perm_check"
                test_file.touch(exist_ok=True)
                test_file.unlink(missing_ok=True)
                return v
            except (PermissionError, OSError) as exc:
                fallback = (Path.cwd() / "data" / "artifacts").resolve()
                fallback.mkdir(parents=True, exist_ok=True)
                import logging

                logging.getLogger("fidp_settings").warning(
                    f"Designated storage_dir '{v}' is not writable ({exc}). "
                    f"Falling back to '{fallback}'."
                )
                return fallback

        # 2. Relative path: resolve against current working directory
        resolved = (Path.cwd() / v).resolve()
        resolved.mkdir(parents=True, exist_ok=True)
        return resolved

    @model_validator(mode="after")
    def _validate_auth_requirements(self) -> AppSettings:
        """Enforce that token-based auth has a secret configured."""
        if self.auth_mode == "token" and not self.jwt_secret:
            raise ValueError(
                "FIDP_JWT_SECRET must be configured when FIDP_AUTH_MODE is set to 'token'."
            )
        return self


@lru_cache
def get_settings() -> AppSettings:
    """Singleton cached application settings."""
    return AppSettings()
