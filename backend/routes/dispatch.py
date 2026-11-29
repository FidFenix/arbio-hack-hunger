"""Field Worker Mobile App routes: personal jobs, same-building merges, status tap-flow & Landlord chat."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from backend.db.client import insert_rows, query_dicts
from backend.models.schemas import DispatchMessageRequest, DispatchStatusPatchRequest
from backend.services.agent_trigger import trigger_agents
from backend.services.state_machine import evaluate_multi_dispatch_rollup

router = APIRouter(prefix="/api/v1", tags=["dispatch"])


def _enrich_dispatches(dispatches: list[dict]) -> list[dict]:
    """Attach unit_name, property_id (building), guest_name, case_title & case_created_at."""
    if not dispatches:
        return []
    units = query_dicts("SELECT unit_id, property_id, name, city, building_part FROM units_snapshot FINAL")
    unit_map = {u["unit_id"]: u for u in units}
    cases = query_dicts(
        "SELECT case_id, guest_name, title, created_at, status FROM ("
        "  SELECT case_id, guest_name, title, created_at, status, updated_at FROM cases ORDER BY updated_at DESC LIMIT 1 BY case_id"
        ")"
    )
    case_map = {c["case_id"]: c for c in cases}

    enriched = []
    for d in dispatches:
        u = unit_map.get(d.get("unit_id", ""), {})
        c = case_map.get(d.get("case_id", ""), {})
        enriched.append({
            **d,
            "property_id": u.get("property_id") or d.get("unit_id") or "",
            "building_name": f"{u.get('city') or 'Building'} · {u.get('building_part') or 'Main'} ({u.get('property_id') or 'N/A'})",
            "unit_name": u.get("name") or d.get("unit_id") or "",
            "guest_name": c.get("guest_name") or "",
            "case_title": c.get("title") or "",
            "case_status": c.get("status") or "",
            "case_created_at": str(c.get("created_at") or ""),
        })
    return enriched


@router.get("/field/workers")
def list_field_workers():
    """Returns all field workers/technicians/staff from ClickHouse with their active job counts."""
    people = query_dicts(
        "SELECT person_id, name, person_type, department, city, languages, shift_availability, is_available "
        "FROM people_snapshot FINAL ORDER BY name ASC"
    )
    dispatches = query_dicts(
        "SELECT dispatch_id, case_id, assigned_people_json, status FROM ("
        "  SELECT dispatch_id, case_id, assigned_people_json, status, updated_at FROM field_dispatches ORDER BY updated_at DESC LIMIT 1 BY dispatch_id"
        ") WHERE status != 'fixed'"
    )
    closed_cases = {
        r["case_id"]
        for r in query_dicts(
            "SELECT case_id, status FROM ("
            "  SELECT case_id, status, updated_at FROM cases ORDER BY updated_at DESC LIMIT 1 BY case_id"
            ") WHERE status = 'closed'"
        )
    }
    job_counts: dict[str, int] = {}
    for d in dispatches:
        if d.get("case_id") in closed_cases:
            continue
        blob = d.get("assigned_people_json") or ""
        for p in people:
            pid = p["person_id"]
            if pid and pid in blob:
                job_counts[pid] = job_counts.get(pid, 0) + 1

    workers = [
        {
            "person_id": p["person_id"],
            "name": p["name"],
            "role": p.get("person_type") or p.get("department") or "Field Worker",
            "city": p.get("city") or "",
            "languages": p.get("languages") or [],
            "shift_availability": p.get("shift_availability") or "",
            "active_job_count": job_counts.get(p["person_id"], 0),
        }
        for p in people
    ]
    workers.sort(key=lambda w: (-w["active_job_count"], w["name"]))
    return {"count": len(workers), "workers": workers}


@router.get("/field/jobs")
def list_field_jobs(person_id: str):
    all_dispatches = query_dicts(
        "SELECT * FROM ("
        "  SELECT * FROM field_dispatches ORDER BY updated_at DESC LIMIT 1 BY dispatch_id"
        ") ORDER BY updated_at DESC"
    )
    mine = [d for d in all_dispatches if person_id in (d.get("assigned_people_json") or "") and d.get("status") != "fixed"]
    enriched = [j for j in _enrich_dispatches(mine) if j.get("case_status") != "closed"]
    dispatch_ids = [d["dispatch_id"] for d in enriched]
    messages = (
        query_dicts(
            "SELECT * FROM dispatch_messages WHERE dispatch_id IN %(ids)s ORDER BY created_at ASC",
            {"ids": tuple(dispatch_ids)},
        )
        if dispatch_ids
        else []
    )
    return {"person_id": person_id, "jobs": enriched, "messages": messages}


@router.get("/poll/field")
def poll_field_for_landlord(status: str = "active_decisions"):
    dispatches = query_dicts(
        "SELECT * FROM ("
        "  SELECT * FROM field_dispatches ORDER BY updated_at DESC LIMIT 1 BY dispatch_id"
        ") ORDER BY updated_at DESC"
    )
    enriched = _enrich_dispatches(dispatches)
    messages = query_dicts("SELECT * FROM dispatch_messages ORDER BY created_at ASC LIMIT 300")
    return {"status_filter": status, "dispatches": enriched, "dispatch_messages": messages}


@router.patch("/dispatches/{dispatch_id}/status")
def update_dispatch_status(dispatch_id: str, req: DispatchStatusPatchRequest):
    rows = query_dicts(
        "SELECT * FROM field_dispatches WHERE dispatch_id = %(did)s ORDER BY updated_at DESC LIMIT 1",
        {"did": dispatch_id},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Dispatch not found")
    d = rows[0]
    now = datetime.now(timezone.utc)
    resolved_at = now if req.status == "fixed" else d["resolved_at"]
    resolved_by = list(set(list(d["resolved_by"]) + ([req.worker_id] if req.status == "fixed" else [])))

    insert_rows("field_dispatches", [[
        d["dispatch_id"], d["case_id"], d["unit_id"], d["department"], d["assigned_team"],
        d["assigned_people_json"], d["instructions"], d["due_at"], d["scheduled_at"],
        req.status, req.resolution_notes or d["resolution_notes"],
        req.root_cause_found or d["root_cause_found"],
        req.work_performed or d["work_performed"],
        req.parts_info or d["parts_info"],
        req.actual_cost_eur or d["actual_cost_eur"],
        1 if req.follow_up_needed else d["follow_up_needed"],
        resolved_by, now, resolved_at,
    ]])

    # Multi-dispatch rollup to parent case
    siblings = query_dicts(
        "SELECT status FROM ("
        "  SELECT status, dispatch_id, updated_at FROM field_dispatches WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1 BY dispatch_id"
        ")",
        {"cid": d["case_id"]},
    )
    rolled_status = evaluate_multi_dispatch_rollup([s["status"] for s in siblings])
    if rolled_status:
        c_rows = query_dicts(
            "SELECT * FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1",
            {"cid": d["case_id"]},
        )
        if c_rows:
            c = c_rows[0]
            insert_rows("cases", [[
                c["case_id"], c["unit_id"], c["reservation_id"], c["impacted_reservation_ids"],
                c["guest_name"], c["preferred_language"], c["source_channel"], c["title"],
                c["urgency"], c["urgency_score"], rolled_status, c["accuracy_score"], c["root_cause_type"],
                c["owner_consent_required"], c["owner_consent_at"], c["selected_option_id"],
                c["created_at"], now, c["closed_at"],
            ]])
            # #3 Proactive SLA Chaser: if field worker reports blocked/parts_ordered, alert guest & wake AI for backup
            if req.status in {"blocked", "parts_ordered"}:
                insert_rows("dispatch_messages", [[
                    f"dmsg-{uuid.uuid4().hex[:10]}", dispatch_id, d["case_id"], "landlord", "Arbio SLA Chaser",
                    "text", f"⚠️ Status '{req.status}' detected — escalating to Landlord & AI to arrange backup/next steps.", [], now
                ]])
                insert_rows("guest_interactions", [[
                    f"int-{uuid.uuid4().hex[:10]}", d["case_id"], c["reservation_id"], "ai_agent", "text",
                    c["preferred_language"],
                    "Quick update: our technician encountered a delay on site, so our operations team is immediately arranging a backup solution and will update you shortly.",
                    "Quick update: our technician encountered a delay on site, so our operations team is immediately arranging a backup solution and will update you shortly.",
                    "", "{}", [], 0, now
                ]])
                if rolled_status == "analyzing_agents":
                    trigger_agents(d["case_id"])

    insert_rows("case_events_log", [[
        f"evt-{uuid.uuid4().hex[:10]}", d["case_id"], "field_worker", req.worker_id,
        "dispatch_status_updated", "", f"Dispatch {dispatch_id} -> {req.status}",
        json.dumps({"dispatch_id": dispatch_id, "status": req.status, "rolled_case_status": rolled_status}), now
    ]])
    return {"dispatch_id": dispatch_id, "status": req.status, "case_status": rolled_status}


@router.post("/dispatches/{dispatch_id}/chase")
def chase_dispatch(dispatch_id: str, escalate: bool = False):
    """#3 Proactive SLA Chaser: ping field worker for ETA, reassure guest, and optionally escalate to AI for backup."""
    rows = query_dicts(
        "SELECT * FROM field_dispatches WHERE dispatch_id = %(did)s ORDER BY updated_at DESC LIMIT 1",
        {"did": dispatch_id},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Dispatch not found")
    d = rows[0]
    now = datetime.now(timezone.utc)

    ping_text = (
        "🔄 Escalated by Landlord: please confirm status immediately — AI is also preparing a backup specialist."
        if escalate
        else "🔔 SLA Chaser: Landlord requested an immediate ETA update on this job. Please tap 'En Route' or reply."
    )
    insert_rows("dispatch_messages", [[
        f"dmsg-{uuid.uuid4().hex[:10]}", dispatch_id, d["case_id"], "landlord", "Arbio SLA Chaser",
        "text", ping_text, [], now
    ]])

    c_rows = query_dicts(
        "SELECT * FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1",
        {"cid": d["case_id"]},
    )
    if c_rows:
        c = c_rows[0]
        insert_rows("guest_interactions", [[
            f"int-{uuid.uuid4().hex[:10]}", d["case_id"], c["reservation_id"], "ai_agent", "text",
            c["preferred_language"],
            "Quick update: we are actively following up with our field team right now to confirm their exact arrival time for you.",
            "Quick update: we are actively following up with our field team right now to confirm their exact arrival time for you.",
            "", "{}", [], 0, now
        ]])
        if escalate and c["status"] != "closed":
            insert_rows("cases", [[
                c["case_id"], c["unit_id"], c["reservation_id"], c["impacted_reservation_ids"],
                c["guest_name"], c["preferred_language"], c["source_channel"], c["title"],
                "Urgent", 95.0, "analyzing_agents", c["accuracy_score"], c["root_cause_type"],
                c["owner_consent_required"], c["owner_consent_at"], c["selected_option_id"],
                c["created_at"], now, c["closed_at"],
            ]])
            insert_rows("agent_memory", [[
                "case", d["case_id"], "sla_chaser_escalation",
                f"Dispatch {dispatch_id} escalated by SLA Chaser — propose backup specialist or relocation.",
                "[]", "[]", ["SLA Chaser triggered: find backup specialist"], now
            ]])
            trigger_agents(d["case_id"])

    insert_rows("case_events_log", [[
        f"evt-{uuid.uuid4().hex[:10]}", d["case_id"], "system", "sla_chaser",
        "sla_chaser_triggered", "", f"Chased dispatch {dispatch_id} (escalate={escalate})",
        json.dumps({"dispatch_id": dispatch_id, "escalate": escalate}), now
    ]])
    return {"dispatch_id": dispatch_id, "chased": True, "escalated": escalate}


@router.post("/dispatches/{dispatch_id}/messages")
def post_dispatch_message(dispatch_id: str, req: DispatchMessageRequest):
    rows = query_dicts(
        "SELECT case_id FROM field_dispatches WHERE dispatch_id = %(did)s ORDER BY updated_at DESC LIMIT 1",
        {"did": dispatch_id},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Dispatch not found")
    now = datetime.now(timezone.utc)
    msg_id = f"dmsg-{uuid.uuid4().hex[:10]}"
    insert_rows("dispatch_messages", [[
        msg_id, dispatch_id, rows[0]["case_id"], req.sender_role, req.sender_name,
        req.input_mode, req.text, req.media_urls, now
    ]])
    return {"message_id": msg_id, "dispatch_id": dispatch_id, "case_id": rows[0]["case_id"]}
