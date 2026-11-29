"""Seed ClickHouse tables from the hackathon data/*.json snapshot."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
SCHEMA_PATH = ROOT / "db" / "schema.sql"


def _load_list(filename: str) -> list[dict[str, Any]]:
    raw = json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    for val in raw.values():
        if isinstance(val, list):
            return val
    return []


def _resolve_ch_connection() -> dict[str, Any]:
    raw_host = (os.getenv("CLICKHOUSE_HOST") or "localhost").strip()
    is_https_prefix = raw_host.startswith("https://")
    host = raw_host.replace("https://", "").replace("http://", "").rstrip("/")
    is_cloud = host.endswith(".clickhouse.cloud") or is_https_prefix

    raw_secure = os.getenv("CLICKHOUSE_SECURE")
    secure = (raw_secure.lower() == "true") if raw_secure is not None else is_cloud

    raw_port = os.getenv("CLICKHOUSE_PORT")
    if is_cloud and (not raw_port or raw_port == "8123"):
        port = 8443
        secure = True
    else:
        port = int(raw_port or ("8443" if secure else "8123"))

    return {
        "host": host,
        "port": port,
        "username": os.getenv("CLICKHOUSE_USER", "default"),
        "password": os.getenv("CLICKHOUSE_PASSWORD", ""),
        "database": os.getenv("CLICKHOUSE_DATABASE", "default"),
        "secure": secure,
        "connect_timeout": 30,
        "send_receive_timeout": 60,
    }


def get_clickhouse_client():
    import clickhouse_connect
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    cfg = _resolve_ch_connection()
    print(f"Connecting to ClickHouse {cfg['host']}:{cfg['port']} (secure={cfg['secure']}, db={cfg['database']})...")
    return clickhouse_connect.get_client(**cfg)


def apply_schema(client, database: str) -> None:
    sql_text = SCHEMA_PATH.read_text(encoding="utf-8")
    # Support any CLICKHOUSE_DATABASE (e.g., 'default' on ClickHouse Cloud or 'arbio' locally)
    sql_text = sql_text.replace("CREATE DATABASE IF NOT EXISTS arbio;", f"CREATE DATABASE IF NOT EXISTS {database};")
    sql_text = sql_text.replace("arbio.", f"{database}.")
    for stmt in [s.strip() for s in sql_text.split(";") if s.strip()]:
        if stmt.startswith("--") and "\n" not in stmt:
            continue
        if database == "default" and stmt.upper().startswith("CREATE DATABASE"):
            continue
        client.command(stmt)


def _infer_building_part(unit: dict[str, Any], prop_map: dict[str, dict[str, Any]]) -> str:
    blob = json.dumps(unit, ensure_ascii=False).lower()
    if "hinterhaus" in blob or "back building" in blob:
        return "Hinterhaus"
    if "vorderhaus" in blob or "front building" in blob:
        return "Vorderhaus"
    parent_id = unit.get("parent")
    if parent_id and parent_id in prop_map:
        pblob = json.dumps(prop_map[parent_id], ensure_ascii=False).lower()
        if "hinterhaus" in pblob or "back building" in pblob:
            return "Hinterhaus"
        if "vorderhaus" in pblob or "front building" in pblob:
            return "Vorderhaus"
    return "Main"


def seed_all(dry_run: bool = False) -> dict[str, int]:
    now = datetime.now(timezone.utc)
    properties = _load_list("properties.json")
    prop_map = {p.get("resourceId", ""): p for p in properties}
    units = _load_list("units.json")
    locks = _load_list("smart_locks.json")
    reservations = _load_list("reservations.json")
    people = _load_list("people.json")
    knowledge = _load_list("knowledge.json")
    emails = _load_list("emails.json")
    repairs = _load_list("cleaning_and_repairs.json")

    # 1. People
    people_rows = []
    for p in people:
        attrs = p.get("attributes") or {}
        desc = p.get("description") or ""
        tags = [w.strip(".,") for w in desc.split() if len(w) > 3][:8]
        people_rows.append([
            str(p.get("_id", "")),
            str(p.get("name", "")),
            str(p.get("type", "Employee")),
            str(p.get("type", "Employee")),
            desc,
            str(attrs.get("city", "")),
            list(attrs.get("languages") or []),
            str(attrs.get("availability", "")),
            tags,
            json.dumps(p.get("contacts") or [], ensure_ascii=False),
            1 if p.get("status", "active") == "active" else 0,
            now,
        ])

    # 2. Units (joining smart locks by name/unit hint)
    unit_rows = []
    for u in units:
        uid = str(u.get("resourceId", ""))
        parent_id = str(u.get("parent", ""))
        prop = prop_map.get(parent_id, {})
        name = str(u.get("sku") or u.get("idReference") or uid)
        city = str(prop.get("city") or "")
        matched_locks = [l for l in locks if any(tok in (l.get("name") or "").lower() for tok in name.lower().split()[:2])]
        unit_rows.append([
            uid,
            parent_id,
            name,
            city,
            _infer_building_part(u, prop_map),
            str((prop.get("operationalInfo") or {}).get("ownerName", "")),
            250.0,
            int(u.get("maxOccupancy") or 2),
            1 if "pet" in json.dumps(u).lower() else 0,
            json.dumps(u.get("equipmentAndAmenities") or [], ensure_ascii=False),
            json.dumps(matched_locks, ensure_ascii=False),
            now,
        ])

    # 3. Reservations
    res_rows = []
    for r in reservations:
        guest = r.get("guest") or {}
        full_name = (
            guest.get("fullName")
            or guest.get("name")
            or f"{guest.get('firstName') or ''} {guest.get('lastName') or ''}".strip()
            or r.get("guestName")
            or ""
        )
        res_rows.append([
            str(r.get("resourceId", "")),
            str(r.get("unitResourceId", "")),
            str(r.get("listingName", "")),
            str(full_name),
            str(guest.get("email") or ""),
            str(guest.get("preferredLanguage") or guest.get("language") or "en"),
            str(r.get("channelName") or ""),
            str(r.get("checkInDate") or r.get("arrivalDate") or ""),
            str(r.get("checkOutDate") or r.get("departureDate") or ""),
            str(r.get("paymentStatus") or r.get("paymentState") or ""),
            str(r.get("status") or r.get("lifecycleState") or ""),
            float(r.get("totalPrice") or 0.0),
            now,
        ])

    # 4. Knowledge Base
    kb_rows = []
    for k in knowledge:
        rev = k.get("latestRevision") or {}
        links = k.get("links") or []
        linked_unit = next((lk.get("resourceId", "") for lk in links if str(lk.get("resourceId", "")).startswith("unt-")), "")
        kb_rows.append([
            str(k.get("resourceId", "")),
            linked_unit,
            str(rev.get("title") or ""),
            list(rev.get("tags") or []),
            str(rev.get("bodyMarkdown") or ""),
            1 if k.get("aiEligible", True) else 0,
            0,
            now,
        ])

    # 5. External Signals (emails + smart lock low battery + cleaning/repairs)
    sig_rows = []
    for e in emails:
        sig_rows.append([
            str(e.get("id", "")),
            "email",
            str(e.get("receivedAt", "")),
            "",
            str(e.get("subject", "")),
            json.dumps(e, ensure_ascii=False),
            1 if e.get("read") else 0,
            0,
            "",
            now,
        ])
    for lk in locks:
        if lk.get("batteryLevel") is not None:
            sig_rows.append([
                str(lk.get("resourceId", "")),
                "lock_battery",
                str(lk.get("lastSeenAt", "")),
                "",
                f"{lk.get('name')} battery {lk.get('batteryLevel')}%",
                json.dumps(lk, ensure_ascii=False),
                0,
                0,
                "",
                now,
            ])
    for j in repairs:
        sig_rows.append([
            f"job-{j.get('jobId')}",
            "cleaning_repair",
            str(j.get("scheduledDate") or ""),
            str(j.get("unitResourceId") or ""),
            str(j.get("name") or ""),
            json.dumps(j, ensure_ascii=False),
            1,
            0,
            "",
            now,
        ])

    counts = {
        "people_snapshot": len(people_rows),
        "units_snapshot": len(unit_rows),
        "reservations_snapshot": len(res_rows),
        "knowledge_base": len(kb_rows),
        "external_signals": len(sig_rows),
    }

    if dry_run:
        return counts

    client = get_clickhouse_client()
    db = os.getenv("CLICKHOUSE_DATABASE", "default")
    apply_schema(client, db)
    client.insert(f"{db}.people_snapshot", people_rows)
    client.insert(f"{db}.units_snapshot", unit_rows)
    client.insert(f"{db}.reservations_snapshot", res_rows)
    client.insert(f"{db}.knowledge_base", kb_rows)
    client.insert(f"{db}.external_signals", sig_rows)
    return counts


if __name__ == "__main__":
    import sys
    dry = "--dry-run" in sys.argv
    result = seed_all(dry_run=dry)
    print(f"Seed {'dry-run ' if dry else ''}complete:", json.dumps(result, indent=2))
