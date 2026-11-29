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
        "  SELECT * FROM case_solutions ORDER BY created_at DESC LIMIT 1 BY case_id, rank"
        ") ORDER BY case_id, rank ASC"
    )
    traces = query_dicts("SELECT * FROM agent_reasoning_traces ORDER BY created_at DESC LIMIT 200")
    people = query_dicts("SELECT person_id, name, department, city, languages, shift_availability, experience_tags FROM people_snapshot FINAL WHERE is_available = 1")
    return {
        "changed": True,
        "cases": cases,
        "solutions": solutions,
        "traces": traces,
        "available_people": people,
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
    rows = query_dicts("SELECT reservation_id FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1", {"cid": case_id})
    if not rows:
        raise HTTPException(status_code=404, detail="Case not found")
    now = datetime.now(timezone.utc)
    interaction_id = f"int-{uuid.uuid4().hex[:10]}"
    insert_rows("guest_interactions", [[
        interaction_id, case_id, rows[0]["reservation_id"], "landlord", req.input_mode,
        req.language, req.text, req.text, "", "{}", [], 0, now
    ]])
    insert_rows("case_events_log", [[
        f"evt-{uuid.uuid4().hex[:10]}", case_id, "landlord", req.landlord_id,
        "landlord_chat_reply", "", req.text[:140], json.dumps({"interaction_id": interaction_id}), now
    ]])
    return {"interaction_id": interaction_id, "case_id": case_id}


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
        # Send clarification question into Guest <-> Landlord chat; keep awaiting_landlord_decision
        insert_rows("guest_interactions", [[
            f"int-{uuid.uuid4().hex[:10]}", case_id, c["reservation_id"], "landlord", "text",
            c["preferred_language"], sol["draft_guest_msg"], sol["draft_guest_msg"], "", "{}", [], 0, now
        ]])
        insert_rows("case_events_log", [[
            f"evt-{uuid.uuid4().hex[:10]}", case_id, req.actor_type, req.actor_id,
            "option_request_info_sent", sol["trace_id"], sol["title"],
            json.dumps({"solution_id": req.solution_id}), now
        ]])
        return {"case_id": case_id, "status": c["status"], "action_type": "request_info", "dispatches": []}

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
