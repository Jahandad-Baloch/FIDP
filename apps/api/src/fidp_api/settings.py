# FILE: apps/api/src/fidp_api/settings.py
"""Process-level configuration, read from FIDP_* environment variables (and an optional .env)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Deployment settings. Per-user preferences live in `UserSettings`, not here."""

    model_config = SettingsConfigDict(env_prefix="FIDP_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://fidp:fidp@localhost:5432/fidp"
    # Safe default: writes inside the working project directory
    # if not overridden by FIDP_STORAGE_DIR
    storage_dir: Path = Path("./data/artifacts")
    master_key: SecretStr | None = None  # Fernet key for the CredentialVault
    auth_mode: Literal["local", "token"] = "local"
    jwt_secret: SecretStr | None = None
    jwt_ttl_s: int = 3600
    cors_origins: list[str] = ["http://localhost:5173"]
    worker_poll_interval_s: float = 1.0
    worker_heartbeat_interval_s: float = 30.0
    webhook_failure_limit: int = 10
    otel_endpoint: str | None = None


@lru_cache
def get_settings() -> AppSettings:
    """Cached settings; call `get_settings.cache_clear()` in tests that change the environment."""
    return AppSettings()
