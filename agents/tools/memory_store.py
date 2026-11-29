"""Persistent ClickHouse-backed Agent Memory (short-term case + long-term landlord/unit/guest)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from agents.config import get_agent_settings
from agents.tools.clickhouse_tools import get_client, query_dicts


def hydrate_memory(case_id: str, unit_id: str = "", landlord_id: str = "supervisor-1", guest_id: str = "") -> dict[str, Any]:
    scopes = [
        ("case", case_id),
        ("unit", unit_id),
        ("landlord", landlord_id),
        ("guest", guest_id),
    ]
    memory: dict[str, list[dict[str, Any]]] = {"case": [], "unit": [], "landlord": [], "guest": []}
    for scope, eid in scopes:
        if not eid:
            continue
        rows = query_dicts(
            "SELECT * FROM agent_memory FINAL WHERE memory_scope = %(sc)s AND entity_id = %(eid)s ORDER BY updated_at DESC LIMIT 10",
            {"sc": scope, "eid": eid},
        )
        memory[scope] = rows
    return memory


def write_memory(
    memory_scope: str,
    entity_id: str,
    memory_key: str,
    summary_text: str,
    chosen_options: list[dict[str, Any]] | None = None,
    rejected_options: list[dict[str, Any]] | None = None,
    landlord_constraints: list[str] | None = None,
) -> None:
    db = get_agent_settings().clickhouse_database
    get_client().insert(
        f"{db}.agent_memory",
        [[
            memory_scope,
            entity_id,
            memory_key,
            summary_text,
            json.dumps(chosen_options or [], ensure_ascii=False),
            json.dumps(rejected_options or [], ensure_ascii=False),
            landlord_constraints or [],
            datetime.now(timezone.utc),
        ]],
    )
