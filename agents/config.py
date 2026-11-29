"""Configuration for the GCP-deployable agents/ runtime."""
from __future__ import annotations

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    clickhouse_host: str = "localhost"
    clickhouse_port: int = 8123
    clickhouse_user: str = "default"
    clickhouse_password: str = ""
    clickhouse_database: str = "arbio"
    clickhouse_secure: bool = False

    google_genai_use_vertexai: bool = False
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    google_cloud_project: str = "arbio-hack-hunger"
    google_cloud_location: str = "europe-west3"

    gradium_api_key: str = ""
    tavily_api_key: str = ""

    simulated_now: str = "2026-11-28T09:15:00+01:00"
    agent_poll_interval_sec: int = 2
    border_watcher_interval_sec: int = 15


@lru_cache
def get_agent_settings() -> AgentSettings:
    return AgentSettings()
