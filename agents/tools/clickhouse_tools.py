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


def _parse_iso_dt(val: Any) -> datetime | None:
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if not val:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def find_same_building_merge_candidate(
    unit_id: str,
    case_id: str,
    request_created_at: Any,
    required_keywords: list[str],
) -> dict[str, Any] | None:
    """Checks if an already-assigned field worker is visiting the SAME building AFTER this request's date
    and has matching expertise — if so, returns the merge candidate so both requests are merged."""
    if not unit_id:
        return None

    units = query_dicts("SELECT unit_id, property_id, name, city, building_part FROM units_snapshot FINAL")
    unit_map = {u["unit_id"]: u for u in units}
    target_unit = unit_map.get(unit_id)
    if not target_unit or not target_unit.get("property_id"):
        return None
    target_prop = target_unit["property_id"]

    req_dt = _parse_iso_dt(request_created_at) or datetime.now(timezone.utc)
    active_dispatches = query_dicts(
        "SELECT * FROM ("
        "  SELECT * FROM field_dispatches ORDER BY updated_at DESC LIMIT 1 BY dispatch_id"
        ") WHERE status IN ('assigned', 'en_route', 'in_apartment')"
    )
    if not active_dispatches:
        return None

    people = query_dicts("SELECT person_id, name, person_type, description, experience_tags FROM people_snapshot FINAL")
    people_map = {p["person_id"]: p for p in people}
    kw_set = [k.lower() for k in required_keywords if k]

    for d in active_dispatches:
        if d.get("case_id") == case_id:
            continue
        d_unit = unit_map.get(d.get("unit_id", ""))
        if not d_unit or d_unit.get("property_id") != target_prop:
            continue

        # Date check: field worker's scheduled/due visit date must be AFTER the new guest request date
        visit_dt = _parse_iso_dt(d.get("scheduled_at") or d.get("due_at"))
        if visit_dt is None or visit_dt <= req_dt:
            continue

        assigned_list = json.loads(d.get("assigned_people_json") or "[]")
        for worker in assigned_list:
            pid = worker.get("person_id", "")
            p_rec = people_map.get(pid, {})
            blob = " ".join([
                str(worker.get("role") or ""),
                str(worker.get("expertise") or ""),
                str(d.get("department") or ""),
                str(d.get("instructions") or ""),
                str(p_rec.get("description") or ""),
                " ".join(p_rec.get("experience_tags") or []),
            ]).lower()
            expertise_match = (not kw_set) or any(kw in blob for kw in kw_set)
            if expertise_match:
                return {
                    "existing_dispatch_id": d["dispatch_id"],
                    "existing_case_id": d["case_id"],
                    "existing_unit_id": d["unit_id"],
                    "existing_unit_name": d_unit.get("name") or d["unit_id"],
                    "property_id": target_prop,
                    "target_unit_name": target_unit.get("name") or unit_id,
                    "scheduled_at": d.get("scheduled_at") or d.get("due_at") or "",
                    "due_at": d.get("due_at") or d.get("scheduled_at") or "",
                    "worker": worker,
                    "reason": (
                        f"{worker.get('name')} is already assigned to the same building ({target_prop}) "
                        f"on {d.get('scheduled_at') or d.get('due_at')} (after this request's date) "
                        f"with matching expertise; merging both requests into one building visit."
                    ),
                }
    return None
