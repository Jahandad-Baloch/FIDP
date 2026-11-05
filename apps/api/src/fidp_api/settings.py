# apps/api/src/fidp_api/settings.py
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Deployment settings. Per-user preferences live in `UserSettings`, not here."""

    model_config = SettingsConfigDict(env_prefix="FIDP_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://fidp:fidp@localhost:5432/fidp"
    storage_dir: Path = Path("./data/artifacts")
    master_key: SecretStr | None = None
    auth_mode: Literal["local", "token"] = "local"
    jwt_secret: SecretStr | None = None
    jwt_ttl_s: int = 3600
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:80", "http://localhost"]
    worker_poll_interval_s: float = 1.0
    worker_heartbeat_interval_s: float = 30.0
    webhook_failure_limit: int = 10
    otel_endpoint: str | None = None

    @field_validator("database_url", mode="after")
    @classmethod
    def _fallback_host_if_local(cls, v: str) -> str:
        # If running directly on the host (not inside a Docker container)
        # and database_url points to 'postgres', route to 'localhost'
        is_inside_container = (
            Path("/.dockerenv").exists()
            or Path("/run/.containerenv").exists()
            or os.environ.get("CONTAINER") is not None
        )
        if not is_inside_container and "@postgres:" in v:
            return v.replace("@postgres:", "@localhost:")
        return v

    @field_validator("storage_dir", mode="after")
    @classmethod
    def _resolve_storage_dir(cls, v: Path) -> Path:
        is_inside_container = (
            Path("/.dockerenv").exists()
            or Path("/run/.containerenv").exists()
            or os.environ.get("CONTAINER") is not None
        )
        # If set to root /data/artifacts on the host without permissions, fallback to repo data/artifacts
        if not is_inside_container and str(v).startswith("/data"):
            repo_root = Path(__file__).resolve().parent.parent.parent.parent.parent
            fallback = repo_root / "data" / "artifacts"
            return fallback
        return v.resolve() if v.is_absolute() else (Path.cwd() / v).resolve()


@lru_cache
def get_settings() -> AppSettings:
    return AppSettings()
