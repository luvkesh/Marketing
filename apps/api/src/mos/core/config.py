from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, RedisDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process configuration, read from environment variables prefixed with ``MOS_``."""

    model_config = SettingsConfigDict(env_prefix="MOS_", env_file=".env", extra="ignore")

    environment: Literal["local", "ci", "staging", "production"] = "local"
    # Application role: DML only, subject to row-level security.
    database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://mos_app_user:mos_app@localhost:5432/mos"),
    )
    # Schema owner: used only by migrations and bootstrap.
    migration_database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://mos:mos@localhost:5432/mos"),
    )
    redis_url: RedisDsn = Field(default=RedisDsn("redis://localhost:6379/0"))
    dependency_timeout_seconds: float = 2.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
