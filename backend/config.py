"""Arbio FastAPI Backend Configuration."""
from __future__ import annotations

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    clickhouse_host: str = "localhost"
    clickhouse_port: int = 8123
    clickhouse_user: str = "default"
    clickhouse_password: str = ""
    clickhouse_database: str = "arbio"
    clickhouse_secure: bool = False

    gradium_api_key: str = ""
    gcs_media_bucket: str = "bucket_leito"
    local_upload_dir: str = "/tmp/uploads"

    simulated_now: str = "2026-11-28T09:15:00+01:00"
    cors_origins: str = "*"


@lru_cache
def get_settings() -> Settings:
    return Settings()
