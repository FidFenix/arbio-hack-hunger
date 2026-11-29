"""ClickHouse client wrapper for FastAPI backend."""
from __future__ import annotations

import threading
from typing import Any

import clickhouse_connect

from backend.config import get_settings

_local = threading.local()


def get_ch_client():
    client = getattr(_local, "ch", None)
    if client is None:
        s = get_settings()
        host = s.clickhouse_host.replace("https://", "").replace("http://", "").rstrip("/")
        is_cloud = host.endswith(".clickhouse.cloud") or s.clickhouse_host.startswith("https://")
        secure = True if is_cloud else s.clickhouse_secure
        port = 8443 if (is_cloud and s.clickhouse_port == 8123) else s.clickhouse_port
        client = clickhouse_connect.get_client(
            host=host,
            port=port,
            username=s.clickhouse_user,
            password=s.clickhouse_password,
            database=s.clickhouse_database,
            secure=secure,
            connect_timeout=30,
            send_receive_timeout=60,
        )
        _local.ch = client
    return client


def query_dicts(sql: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    client = get_ch_client()
    res = client.query(sql, parameters=parameters or {})
    cols = res.column_names
    return [dict(zip(cols, row)) for row in res.result_rows]


def insert_rows(table: str, rows: list[list[Any]], column_names: list[str] | None = None) -> None:
    if not rows:
        return
    client = get_ch_client()
    db = get_settings().clickhouse_database
    client.insert(f"{db}.{table}", rows, column_names=column_names)
