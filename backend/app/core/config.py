from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "MiHome Dashboard"
    database_url: str = (
        "postgresql+asyncpg://mihome:mihome_change_me_please@localhost:5432/mihome_dashboard"
    )
    app_secret_key: str = ""
    secret_key_file: str = "./data/secrets/app_secret.key"
    spec_cache_dir: str = "./data/spec_cache"
    static_dir: str = "./static"
    default_poll_interval_sec: int = 5
    miot_batch_size: int = 80
    demo_mode: bool = False
    tz: str = "Asia/Shanghai"
    jwt_expire_hours: int = 24 * 14  # 14 days
    cookie_name: str = "mihome_session"
    cookie_secure: bool = False  # Set True if behind HTTPS reverse proxy
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080"

    @property
    def sync_database_url(self) -> str:
        """Return psycopg v3 sync URL for Alembic migrations."""
        if "+asyncpg" in self.database_url:
            return self.database_url.replace("+asyncpg", "+psycopg")
        return self.database_url

    @property
    def raw_asyncpg_dsn(self) -> str:
        """Return plain postgresql:// DSN for direct asyncpg LISTEN/NOTIFY."""
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://")

    def resolve_secret_key(self) -> str:
        """Resolve APP_SECRET_KEY from env, persisted file, or generate once."""
        if self.app_secret_key and len(self.app_secret_key.strip()) >= 16:
            return self.app_secret_key.strip()

        key_path = Path(self.secret_key_file)
        if key_path.exists():
            stored = key_path.read_text(encoding="utf-8").strip()
            if len(stored) >= 16:
                return stored

        key_path.parent.mkdir(parents=True, exist_ok=True)
        generated = secrets.token_urlsafe(48)
        key_path.write_text(generated, encoding="utf-8")
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        return generated


@lru_cache
def get_settings() -> Settings:
    return Settings()
