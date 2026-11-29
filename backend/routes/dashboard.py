"""Supervisor / Landlord 4-Tab Dashboard routes, SSE live progress, chat & Re-Analyze loop."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from backend.db.client import insert_rows, query_dicts
from backend.models.schemas import (
    AssignedPerson,
    LandlordMessageRequest,
    LandlordReanalyzeRequest,
    SelectOptionRequest,
)
from backend.services.agent_trigger import trigger_agents
from backend.services.dispatcher import create_dispatches_for_option
from backend.services.state_machine import validate_case_transition

router = APIRouter(prefix="/api/v1", tags=["dashboard"])


@router.get("/poll/dashboard")
def poll_dashboard(since: str | None = None):
    cases = query_dicts(
        "SELECT * FROM ("
        "  SELECT * FROM cases ORDER BY updated_at DESC LIMIT 1 BY case_id"
        ") ORDER BY urgency_score DESC, updated_at DESC"
    )
    solutions = query_dicts(
        "SELECT * FROM ("
        "  SELECT * FROM case_solutions ORDER BY updated_at DESC LIMIT 1 BY case_id, rank"
        ") ORDER BY case_id, rank ASC"
    )
    traces = query_dicts("SELECT * FROM agent_reasoning_traces ORDER BY created_at DESC LIMIT 200")
    people = query_dicts("SELECT person_id, name, department, city, languages, shift_availability, experience_tags FROM people_snapshot FINAL WHERE is_available = 1")
    dispatches = query_dicts(
        "SELECT dispatch_id, instructions, status FROM ("
        "  SELECT dispatch_id, instructions, status, updated_at FROM field_dispatches ORDER BY updated_at DESC LIMIT 1 BY dispatch_id"
        ")"
    )
    repair_signals = query_dicts(
        "SELECT linked_unit_id FROM external_signals FINAL WHERE signal_type = 'cleaning_repair' AND linked_unit_id != ''"
    )

    # #6: Recurring Unit Issue detection (cases + repair history per unit_id)
    unit_counts: dict[str, int] = {}
    for c in cases:
        uid = c.get("unit_id") or ""
        if uid:
            unit_counts[uid] = unit_counts.get(uid, 0) + 1
    for rs in repair_signals:
        uid = rs.get("linked_unit_id") or ""
        if uid:
            unit_counts[uid] = unit_counts.get(uid, 0) + 1

    for c in cases:
        uid = c.get("unit_id") or ""
        cnt = unit_counts.get(uid, 0)
        c["unit_issue_count"] = cnt
        c["is_recurring_unit"] = bool(uid and cnt >= 2)

    # #1: Live Operations KPI Metrics
    total_cases = len(cases)
    auto_resolved_count = sum(1 for c in cases if c.get("status") in {"ai_self_service_attempt", "self_resolved"})
    auto_resolved_pct = round((auto_resolved_count / total_cases) * 100, 1) if total_cases else 0.0
    open_urgent_count = sum(
        1 for c in cases
        if c.get("status") not in {"closed", "self_resolved", "ai_self_service_attempt"}
        and c.get("urgency") in {"Urgent", "High"}
    )
    merged_visits_saved = sum(1 for d in dispatches if "MERGED SAME BUILDING" in str(d.get("instructions") or ""))

    solved_durations_min: list[float] = []
    for c in cases:
        if c.get("status") in {"closed", "self_resolved", "ai_self_service_attempt", "awaiting_guest_confirmation"}:
            start = c.get("created_at")
            end = c.get("closed_at") or c.get("updated_at")
            if isinstance(start, datetime) and isinstance(end, datetime):
                mins = max(0.0, (end - start).total_seconds() / 60.0)
                solved_durations_min.append(mins)
    avg_resolution_min = round(sum(solved_durations_min) / len(solved_durations_min), 1) if solved_durations_min else 0.0

    return {
        "changed": True,
        "cases": cases,
        "solutions": solutions,
        "traces": traces,
        "available_people": people,
        "metrics": {
            "total_cases": total_cases,
            "auto_resolved_count": auto_resolved_count,
            "auto_resolved_pct": auto_resolved_pct,
            "avg_resolution_min": avg_resolution_min,
            "merged_visits_saved": merged_visits_saved,
            "open_urgent_count": open_urgent_count,
        },
    }


@router.get("/cases/{case_id}/progress/stream")
async def stream_agent_progress(case_id: str):
    """SSE endpoint streaming live Orchestrator & sub-agent step events while analyzing_agents."""

    async def event_generator():
        seen_ids: set[str] = set()
        for _ in range(120):  # max ~48s stream safety cap
            events = query_dicts(
                "SELECT event_id, actor_id, action, summary, event_ts FROM case_events_log "
                "WHERE case_id = %(cid)s AND actor_type = 'agent' ORDER BY event_ts ASC",
                {"cid": case_id},
            )
            for ev in events:
                if ev["event_id"] not in seen_ids:
                    seen_ids.add(ev["event_id"])
                    payload = {
                        "event_id": ev["event_id"],
                        "agent_name": ev["actor_id"],
                        "action": ev["action"],
                        "summary": ev["summary"],
                        "ts": str(ev["event_ts"]),
                    }
                    yield f"data: {json.dumps(payload)}\n\n"

            case_rows = query_dicts("SELECT status FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1", {"cid": case_id})
            if case_rows and case_rows[0]["status"] not in {"intake", "analyzing_agents"}:
                yield f"event: done\ndata: {json.dumps({'status': case_rows[0]['status']})}\n\n"
                break
            await asyncio.sleep(0.4)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.post("/cases/{case_id}/messages")
def send_landlord_message(case_id: str, req: LandlordMessageRequest):
    rows = query_dicts("SELECT * FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1", {"cid": case_id})
    if not rows:
        raise HTTPException(status_code=404, detail="Case not found")
    c = rows[0]
    now = datetime.now(timezone.utc)
    interaction_id = f"int-{uuid.uuid4().hex[:10]}"
    insert_rows("guest_interactions", [[
        interaction_id, case_id, c["reservation_id"], "landlord", req.input_mode,
        req.language, req.text, req.text, "", "{}", [], 0, now
    ]])
    next_status = "awaiting_guest_input" if c["status"] in {"intake", "analyzing_agents", "awaiting_landlord_decision"} else c["status"]
    if next_status != c["status"]:
        insert_rows("cases", [[
            c["case_id"], c["unit_id"], c["reservation_id"], c["impacted_reservation_ids"],
            c["guest_name"], c["preferred_language"], c["source_channel"], c["title"],
            c["urgency"], c["urgency_score"], next_status, c["accuracy_score"], c["root_cause_type"],
            c["owner_consent_required"], c["owner_consent_at"], c["selected_option_id"],
            c["created_at"], now, c["closed_at"],
        ]])
    insert_rows("case_events_log", [[
        f"evt-{uuid.uuid4().hex[:10]}", case_id, "landlord", req.landlord_id,
        "landlord_chat_reply", "", req.text[:140], json.dumps({"interaction_id": interaction_id, "status": next_status}), now
    ]])
    return {"interaction_id": interaction_id, "case_id": case_id, "status": next_status}


@router.post("/cases/{case_id}/reanalyze")
def reanalyze_with_landlord_context(case_id: str, req: LandlordReanalyzeRequest):
    rows = query_dicts("SELECT * FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1", {"cid": case_id})
    if not rows:
        raise HTTPException(status_code=404, detail="Case not found")
    c = rows[0]
    validate_case_transition(c["status"], "analyzing_agents")
    now = datetime.now(timezone.utc)

    insert_rows("cases", [[
        c["case_id"], c["unit_id"], c["reservation_id"], c["impacted_reservation_ids"],
        c["guest_name"], c["preferred_language"], c["source_channel"], c["title"],
        c["urgency"], c["urgency_score"], "analyzing_agents", c["accuracy_score"], c["root_cause_type"],
        c["owner_consent_required"], c["owner_consent_at"], c["selected_option_id"],
        c["created_at"], now, c["closed_at"],
    ]])
    insert_rows("agent_memory", [[
        "case", case_id, "landlord_reanalyze_note", req.additional_context, "[]", "[]",
        [req.additional_context], now
    ]])
    insert_rows("case_events_log", [[
        f"evt-{uuid.uuid4().hex[:10]}", case_id, "landlord", req.landlord_id,
        "landlord_reanalyze", "", req.additional_context[:160],
        json.dumps({"additional_context": req.additional_context}), now
    ]])
    trigger_agents(case_id)
    return {"case_id": case_id, "status": "analyzing_agents"}


@router.post("/cases/{case_id}/select-option")
def select_solution_option(case_id: str, req: SelectOptionRequest):
    cases = query_dicts("SELECT * FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1", {"cid": case_id})
    if not cases:
        raise HTTPException(status_code=404, detail="Case not found")
    sols = query_dicts(
        "SELECT * FROM case_solutions FINAL WHERE case_id = %(cid)s AND solution_id = %(sid)s",
        {"cid": case_id, "sid": req.solution_id},
    )
    if not sols:
        raise HTTPException(status_code=404, detail="Solution option not found")

    c = cases[0]
    sol = sols[0]
    now = datetime.now(timezone.utc)

    if sol["action_type"] == "request_info":
        # Send clarification question into Guest <-> Landlord chat and mark awaiting_guest_input
        insert_rows("guest_interactions", [[
            f"int-{uuid.uuid4().hex[:10]}", case_id, c["reservation_id"], "landlord", "text",
            c["preferred_language"], sol["draft_guest_msg"], sol["draft_guest_msg"], "", "{}", [], 0, now
        ]])
        insert_rows("cases", [[
            c["case_id"], c["unit_id"], c["reservation_id"], c["impacted_reservation_ids"],
            c["guest_name"], c["preferred_language"], c["source_channel"], c["title"],
            c["urgency"], c["urgency_score"], "awaiting_guest_input", c["accuracy_score"], c["root_cause_type"],
            c["owner_consent_required"], c["owner_consent_at"], req.solution_id, c["created_at"], now, c["closed_at"],
        ]])
        insert_rows("case_events_log", [[
            f"evt-{uuid.uuid4().hex[:10]}", case_id, req.actor_type, req.actor_id,
            "option_request_info_sent", sol["trace_id"], sol["title"],
            json.dumps({"solution_id": req.solution_id}), now
        ]])
        return {"case_id": case_id, "status": "awaiting_guest_input", "action_type": "request_info", "dispatches": []}

    validate_case_transition(c["status"], "dispatched")
    raw_people = json.loads(sol["assigned_people_json"] or "[]")
    people = req.override_people if req.override_people is not None else [AssignedPerson(**p) for p in raw_people]

    dispatches = create_dispatches_for_option(
        case_id=case_id,
        unit_id=c["unit_id"],
        solution_title=sol["title"],
        strategy=sol["strategy"],
        assigned_people=people,
    )

    consent_at = now if (req.owner_consent_granted or not sol["requires_owner_consent"]) else c["owner_consent_at"]
    insert_rows("cases", [[
        c["case_id"], c["unit_id"], c["reservation_id"], c["impacted_reservation_ids"],
        c["guest_name"], c["preferred_language"], c["source_channel"], c["title"],
        c["urgency"], c["urgency_score"], "dispatched", c["accuracy_score"], c["root_cause_type"],
        c["owner_consent_required"], consent_at, req.solution_id, c["created_at"], now, c["closed_at"],
    ]])
    insert_rows("agent_memory", [[
        "landlord", req.actor_id, f"chosen_{case_id}", f"Chose '{sol['title']}' ({sol['action_type']})",
        json.dumps([{"solution_id": req.solution_id, "title": sol["title"], "strategy": sol["strategy"]}]),
        "[]", [req.decision_note] if req.decision_note else [], now
    ]])
    insert_rows("case_events_log", [[
        f"evt-{uuid.uuid4().hex[:10]}", case_id, req.actor_type, req.actor_id,
        "option_selected", sol["trace_id"], f"Approved Option {sol['rank']}: {sol['title']}",
        json.dumps({"solution_id": req.solution_id, "decision_note": req.decision_note, "dispatches": dispatches}), now
    ]])
    return {"case_id": case_id, "status": "dispatched", "dispatches": dispatches}


@router.post("/cases/{case_id}/close")
def close_case_as_solved(case_id: str, landlord_id: str = "supervisor-1"):
    """Allows the Landlord to manually close any open ticket as solved (moves to Tab 4 History & Audit)."""
    rows = query_dicts("SELECT * FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1", {"cid": case_id})
    if not rows:
        raise HTTPException(status_code=404, detail="Case not found")
    c = rows[0]
    now = datetime.now(timezone.utc)
    if c["status"] != "closed":
        insert_rows("cases", [[
            c["case_id"], c["unit_id"], c["reservation_id"], c["impacted_reservation_ids"],
            c["guest_name"], c["preferred_language"], c["source_channel"], c["title"],
            c["urgency"], c["urgency_score"], "closed", c["accuracy_score"], c["root_cause_type"],
            c["owner_consent_required"], c["owner_consent_at"], c["selected_option_id"],
            c["created_at"], now, now,
        ]])
        # Also mark any active field dispatches for this case as fixed so they disappear from the Field App
        open_dispatches = query_dicts(
            "SELECT * FROM ("
            "  SELECT * FROM field_dispatches WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1 BY dispatch_id"
            ") WHERE status != 'fixed'",
            {"cid": case_id},
        )
        if open_dispatches:
            insert_rows("field_dispatches", [
                [
                    d["dispatch_id"], d["case_id"], d["unit_id"], d["department"], d["assigned_team"],
                    d["assigned_people_json"], d["instructions"], d["due_at"], d["scheduled_at"],
                    "fixed", d["resolution_notes"] or "Closed by landlord",
                    d["root_cause_found"], d["work_performed"], d["parts_info"],
                    d["actual_cost_eur"], d["follow_up_needed"], d["resolved_by"], now, now,
                ]
                for d in open_dispatches
            ])
        insert_rows("case_events_log", [[
            f"evt-{uuid.uuid4().hex[:10]}", case_id, "landlord", landlord_id,
            "landlord_closed_case", "", "Landlord manually closed ticket as solved", "{}", now
        ]])
    return {"case_id": case_id, "status": "closed", "closed_at": now.isoformat()}
