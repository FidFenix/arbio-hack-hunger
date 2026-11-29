"""ClickHouse tools for the 6-agent crew (reads, progress events, writes)."""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

import clickhouse_connect

from agents.config import get_agent_settings

_local = threading.local()


def get_client():
    client = getattr(_local, "ch", None)
    if client is None:
        s = get_agent_settings()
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


def query_dicts(sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    res = get_client().query(sql, parameters=params or {})
    return [dict(zip(res.column_names, r)) for r in res.result_rows]


def emit_progress_event(case_id: str, agent_name: str, action: str, summary: str, trace_id: str = "") -> None:
    """Writes a lightweight event to case_events_log tailed by Landlord Tab 1 SSE stream."""
    db = get_agent_settings().clickhouse_database
    get_client().insert(
        f"{db}.case_events_log",
        [[
            f"evt-{uuid.uuid4().hex[:10]}",
            case_id,
            "agent",
            agent_name,
            action,
            trace_id,
            summary,
            json.dumps({"agent": agent_name, "summary": summary}),
            datetime.now(timezone.utc),
        ]],
    )


def fetch_unit_context(unit_id: str) -> dict[str, Any]:
    units = query_dicts("SELECT * FROM units_snapshot FINAL WHERE unit_id = %(uid)s", {"uid": unit_id})
    kb = query_dicts("SELECT * FROM knowledge_base FINAL WHERE unit_id = %(uid)s OR unit_id = ''", {"uid": unit_id})
    signals = query_dicts(
        "SELECT * FROM external_signals FINAL WHERE linked_unit_id = %(uid)s OR signal_type = 'email' ORDER BY received_at DESC LIMIT 40",
        {"uid": unit_id},
    )
    return {
        "unit": units[0] if units else {},
        "knowledge": kb,
        "external_signals": signals,
    }


def score_people_from_clickhouse(city: str, required_keywords: list[str], language: str = "en") -> list[dict[str, Any]]:
    """Step 1 of ResourceReasoningAssignAgent: <10ms grounded ClickHouse candidate scoring."""
    people = query_dicts("SELECT * FROM people_snapshot FINAL WHERE is_available = 1")
    active = query_dicts(
        "SELECT assigned_people_json FROM field_dispatches FINAL WHERE status IN ('assigned','en_route','in_apartment')"
    )
    active_blob = " ".join(r.get("assigned_people_json", "") for r in active)

    scored: list[dict[str, Any]] = []
    for p in people:
        p_city = (p.get("city") or "").lower()
        city_match = 1.0 if (not city or city.lower() in p_city or p_city == "remote") else 0.0
        avail_text = (p.get("shift_availability") or "").lower()
        # Check weekend availability against SIMULATED_NOW (Sat 2026-11-28)
        shift_avail = 0.0 if ("not reachable on weekends" in avail_text or ("mon to fri" in avail_text and "weekend" not in avail_text and "on call" not in avail_text)) else 1.0
        desc_tags = f"{p.get('description', '')} {' '.join(p.get('experience_tags') or [])}".lower()
        exp_hits = sum(1 for kw in required_keywords if kw.lower() in desc_tags)
        exp_match = min(1.0, exp_hits / max(1, len(required_keywords))) if required_keywords else 0.5
        langs = [lg.lower() for lg in (p.get("languages") or [])]
        lang_match = 1.0 if language.lower() in langs or "en" in langs else 0.3

        base_score = round((0.35 * city_match + 0.30 * shift_avail + 0.20 * exp_match + 0.15 * lang_match) * 100, 1)
        busy_jobs = active_blob.count(p.get("person_id", "__none__"))
        scored.append({**p, "base_score": base_score, "active_jobs": busy_jobs})

    scored.sort(key=lambda x: (x["base_score"], -x["active_jobs"]), reverse=True)
    return scored[:8]
