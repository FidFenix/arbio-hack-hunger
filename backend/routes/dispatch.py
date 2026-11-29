"""Field Worker Mobile App routes: personal jobs, status tap-flow & private Field <-> Landlord chat."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from backend.db.client import insert_rows, query_dicts
from backend.models.schemas import DispatchMessageRequest, DispatchStatusPatchRequest
from backend.services.state_machine import evaluate_multi_dispatch_rollup

router = APIRouter(prefix="/api/v1", tags=["dispatch"])


@router.get("/field/jobs")
def list_field_jobs(person_id: str):
    all_dispatches = query_dicts("SELECT * FROM field_dispatches FINAL ORDER BY updated_at DESC")
    mine = [d for d in all_dispatches if person_id in (d.get("assigned_people_json") or "")]
    dispatch_ids = [d["dispatch_id"] for d in mine]
    messages = (
        query_dicts(
            "SELECT * FROM dispatch_messages WHERE dispatch_id IN %(ids)s ORDER BY created_at ASC",
            {"ids": tuple(dispatch_ids)},
        )
        if dispatch_ids
        else []
    )
    return {"person_id": person_id, "jobs": mine, "messages": messages}


@router.get("/poll/field")
def poll_field_for_landlord(status: str = "active_decisions"):
    dispatches = query_dicts("SELECT * FROM field_dispatches FINAL ORDER BY updated_at DESC")
    messages = query_dicts("SELECT * FROM dispatch_messages ORDER BY created_at ASC LIMIT 300")
    return {"status_filter": status, "dispatches": dispatches, "dispatch_messages": messages}


@router.patch("/dispatches/{dispatch_id}/status")
def update_dispatch_status(dispatch_id: str, req: DispatchStatusPatchRequest):
    rows = query_dicts("SELECT * FROM field_dispatches FINAL WHERE dispatch_id = %(did)s", {"did": dispatch_id})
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
    siblings = query_dicts("SELECT status FROM field_dispatches FINAL WHERE case_id = %(cid)s", {"cid": d["case_id"]})
    rolled_status = evaluate_multi_dispatch_rollup([s["status"] for s in siblings])
    if rolled_status:
        c_rows = query_dicts("SELECT * FROM cases FINAL WHERE case_id = %(cid)s", {"cid": d["case_id"]})
        if c_rows:
            c = c_rows[0]
            insert_rows("cases", [[
                c["case_id"], c["unit_id"], c["reservation_id"], c["impacted_reservation_ids"],
                c["guest_name"], c["preferred_language"], c["source_channel"], c["title"],
                c["urgency"], c["urgency_score"], rolled_status, c["accuracy_score"], c["root_cause_type"],
                c["owner_consent_required"], c["owner_consent_at"], c["selected_option_id"],
                c["created_at"], now, c["closed_at"],
            ]])

    insert_rows("case_events_log", [[
        f"evt-{uuid.uuid4().hex[:10]}", d["case_id"], "field_worker", req.worker_id,
        "dispatch_status_updated", "", f"Dispatch {dispatch_id} -> {req.status}",
        json.dumps({"dispatch_id": dispatch_id, "status": req.status, "rolled_case_status": rolled_status}), now
    ]])
    return {"dispatch_id": dispatch_id, "status": req.status, "case_status": rolled_status}


@router.post("/dispatches/{dispatch_id}/messages")
def post_dispatch_message(dispatch_id: str, req: DispatchMessageRequest):
    rows = query_dicts("SELECT case_id FROM field_dispatches FINAL WHERE dispatch_id = %(did)s", {"did": dispatch_id})
    if not rows:
        raise HTTPException(status_code=404, detail="Dispatch not found")
    now = datetime.now(timezone.utc)
    msg_id = f"dmsg-{uuid.uuid4().hex[:10]}"
    insert_rows("dispatch_messages", [[
        msg_id, dispatch_id, rows[0]["case_id"], req.sender_role, req.sender_name,
        req.input_mode, req.text, req.media_urls, now
    ]])
    return {"message_id": msg_id, "dispatch_id": dispatch_id, "case_id": rows[0]["case_id"]}
