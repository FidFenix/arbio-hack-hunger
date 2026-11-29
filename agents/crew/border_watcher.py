"""Agent 6: BorderCaseWatcherAgent — Pure SQL/Python 15s proactive scanner."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from agents.config import get_agent_settings
from agents.tools.clickhouse_tools import get_client, query_dicts


def scan_border_cases() -> list[str]:
    """Scans ClickHouse for low smart-lock batteries (<=15%) and unread building/door-code emails."""
    created_cases: list[str] = []
    db = get_agent_settings().clickhouse_database
    now = datetime.now(timezone.utc)

    def _mark_processed(sig: dict, case_id: str) -> None:
        get_client().insert(
            f"{db}.external_signals",
            [[
                sig.get("signal_id", ""),
                sig.get("signal_type", ""),
                sig.get("received_at", ""),
                sig.get("linked_unit_id", ""),
                sig.get("subject_or_title", ""),
                sig.get("payload_json", "{}"),
                int(sig.get("is_read", 0)),
                1,
                case_id,
                now,
            ]],
        )

    def _case_exists(case_id: str) -> bool:
        rows = query_dicts("SELECT case_id FROM cases WHERE case_id = %(cid)s LIMIT 1", {"cid": case_id})
        return bool(rows)

    # 1. Low lock battery <= 15%
    low_locks = query_dicts(
        "SELECT * FROM external_signals FINAL WHERE signal_type = 'lock_battery' AND processed = 0"
    )
    for sig in low_locks:
        payload = json.loads(sig.get("payload_json") or "{}")
        batt = payload.get("batteryLevel")
        if batt is not None and batt <= 15:
            sig_key = str(sig.get("signal_id") or uuid.uuid4().hex[:8]).replace("-", "")[:10]
            case_id = f"cas-batt-{sig_key}"
            if not _case_exists(case_id):
                get_client().insert(
                    f"{db}.cases",
                    [[
                        case_id, sig.get("linked_unit_id", ""), "", [], "Proactive Alert", "en",
                        "border_watcher", f"Critical lock battery ({batt}%): {payload.get('name', '')}",
                        "High", 85.0, "intake", 0.0, "unit", 0, None, "", now, now, None
                    ]],
                )
                created_cases.append(case_id)
            _mark_processed(sig, case_id)

    # 2. Unread ops emails (building outages, door code rotation, noise complaints)
    unread_emails = query_dicts(
        "SELECT * FROM external_signals FINAL WHERE signal_type = 'email' AND is_read = 0 AND processed = 0"
    )
    for sig in unread_emails:
        subj = (sig.get("subject_or_title") or "").lower()
        if any(k in subj for k in ("türcode", "heizung", "lärm", "wartung")):
            sig_key = str(sig.get("signal_id") or uuid.uuid4().hex[:8]).replace("-", "")[:10]
            case_id = f"cas-mail-{sig_key}"
            if not _case_exists(case_id):
                get_client().insert(
                    f"{db}.cases",
                    [[
                        case_id, sig.get("linked_unit_id", ""), "", [], "Proactive Alert", "de",
                        "border_watcher", f"Unread ops email: {sig.get('subject_or_title', '')}",
                        "High", 80.0, "intake", 0.0, "building", 0, None, "", now, now, None
                    ]],
                )
                created_cases.append(case_id)
            _mark_processed(sig, case_id)

    return created_cases
