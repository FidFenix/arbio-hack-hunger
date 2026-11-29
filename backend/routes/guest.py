"""Guest intake (video, pictures, voice, text), polling, and confirmation routes."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from backend.db.client import insert_rows, query_dicts
from backend.models.schemas import GuestConfirmRequest, GuestIntakeTextRequest
from backend.services.agent_trigger import trigger_agents
from backend.services.media_storage import read_media_bytes, store_media_bytes
from backend.services.state_machine import validate_case_transition

router = APIRouter(prefix="/api/v1", tags=["guest"])


@router.get("/guests")
def list_guests():
    """Returns all guests from ClickHouse joined with their unit/room, city, building_part & latest active case."""
    reservations = query_dicts(
        "SELECT reservation_id, unit_id, listing_name, guest_name, guest_email, "
        "preferred_language, channel_name, arrival_date, departure_date, status "
        "FROM reservations_snapshot FINAL "
        "WHERE guest_name != '' "
        "ORDER BY arrival_date DESC"
    )
    units = query_dicts("SELECT unit_id, name, city, building_part FROM units_snapshot FINAL")
    unit_map = {u["unit_id"]: u for u in units}

    active_cases = query_dicts(
        "SELECT case_id, reservation_id, status FROM ("
        "  SELECT case_id, reservation_id, status, updated_at FROM cases ORDER BY updated_at DESC LIMIT 1 BY case_id"
        ") WHERE status != 'closed' ORDER BY updated_at DESC"
    )
    case_by_res: dict[str, dict] = {}
    for c in active_cases:
        if c["reservation_id"] and c["reservation_id"] not in case_by_res:
            case_by_res[c["reservation_id"]] = c

    guests = []
    for r in reservations:
        u = unit_map.get(r["unit_id"], {})
        c = case_by_res.get(r["reservation_id"])
        guests.append({
            "reservation_id": r["reservation_id"],
            "guest_name": r["guest_name"],
            "guest_email": r["guest_email"],
            "preferred_language": r["preferred_language"] or "en",
            "channel_name": r["channel_name"],
            "unit_id": r["unit_id"],
            "unit_name": r["listing_name"] or u.get("name") or r["unit_id"],
            "city": u.get("city") or "",
            "building_part": u.get("building_part") or "",
            "arrival_date": r["arrival_date"],
            "departure_date": r["departure_date"],
            "reservation_status": r["status"],
            "active_case_id": c["case_id"] if c else None,
            "active_case_status": c["status"] if c else None,
        })
    return {"count": len(guests), "guests": guests}


@router.post("/intake/text")
def intake_text(req: GuestIntakeTextRequest):
    now = datetime.now(timezone.utc)
    normalized_text = req.text.strip()

    # Reuse an existing open case for this reservation if case_id wasn't supplied
    existing: list[dict] = []
    if req.case_id:
        existing = query_dicts(
            "SELECT * FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1",
            {"cid": req.case_id},
        )
    elif req.reservation_id:
        existing = query_dicts(
            "SELECT * FROM ("
            "  SELECT * FROM cases WHERE reservation_id = %(rid)s ORDER BY updated_at DESC LIMIT 1 BY case_id"
            ") WHERE status != 'closed' ORDER BY updated_at DESC LIMIT 1",
            {"rid": req.reservation_id},
        )

    case_id = existing[0]["case_id"] if existing else (req.case_id or f"cas-{uuid.uuid4().hex[:10]}")
    interaction_id = f"int-{uuid.uuid4().hex[:10]}"

    # Deduplicate exact repeat message from the same guest on the same open case
    if existing:
        last_msgs = query_dicts(
            "SELECT raw_or_transcript_native FROM guest_interactions "
            "WHERE case_id = %(cid)s AND sender_role = 'guest' ORDER BY created_at DESC LIMIT 1",
            {"cid": case_id},
        )
        if last_msgs and (last_msgs[0].get("raw_or_transcript_native") or "").strip().lower() == normalized_text.lower():
            return {"case_id": case_id, "interaction_id": "", "status": existing[0]["status"], "duplicate": True}

    if not existing:
        insert_rows("cases", [[
            case_id, req.unit_id, req.reservation_id, [], req.guest_name, req.language,
            "guest_app", normalized_text[:90], "Medium", 50.0, "intake", 0.0, "unit", 0, None, "", now, now, None
        ]])
    else:
        c = existing[0]
        # If guest sends a new follow-up message, re-run agents to update proposals
        next_status = (
            "analyzing_agents"
            if c["status"] in {"ai_self_service_attempt", "self_resolved", "awaiting_guest_confirmation", "awaiting_guest_input", "awaiting_landlord_decision"}
            else c["status"]
        )
        insert_rows("cases", [[
            c["case_id"], c["unit_id"], c["reservation_id"], c["impacted_reservation_ids"],
            c["guest_name"], c["preferred_language"], c["source_channel"], c["title"],
            c["urgency"], c["urgency_score"], next_status, c["accuracy_score"], c["root_cause_type"],
            c["owner_consent_required"], c["owner_consent_at"], c["selected_option_id"],
            c["created_at"], now, c["closed_at"],
        ]])

    insert_rows("guest_interactions", [[
        interaction_id, case_id, req.reservation_id, "guest", req.input_mode, req.language,
        normalized_text, normalized_text, "", "{}", [], 0, now
    ]])
    insert_rows("case_events_log", [[
        f"evt-{uuid.uuid4().hex[:10]}", case_id, "guest", req.reservation_id,
        "guest_message", "", normalized_text[:140], json.dumps({"interaction_id": interaction_id}), now
    ]])
    final_status = "intake" if not existing else next_status
    if final_status in {"intake", "analyzing_agents"}:
        trigger_agents(case_id)
    return {"case_id": case_id, "interaction_id": interaction_id, "status": final_status}


@router.get("/media")
def proxy_media(uri: str):
    """Streams gs:// or /uploads/ media (images, videos, audio) to the browser dashboard."""
    try:
        data, mime = read_media_bytes(uri)
        return Response(content=data, media_type=mime, headers={"Cache-Control": "public, max-age=3600"})
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Media unavailable: {exc}")


@router.post("/intake/media")
async def intake_media(
    reservation_id: str = Form(...),
    unit_id: str = Form(...),
    guest_name: str = Form(""),
    language: str = Form("en"),
    input_mode: str = Form("video"),  # video | image | voice
    caption: str = Form(""),
    case_id: str | None = Form(None),
    files: list[UploadFile] = File(...),
):
    now = datetime.now(timezone.utc)
    interaction_id = f"int-{uuid.uuid4().hex[:10]}"

    existing: list[dict] = []
    if case_id:
        existing = query_dicts(
            "SELECT * FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1",
            {"cid": case_id},
        )
    elif reservation_id:
        existing = query_dicts(
            "SELECT * FROM ("
            "  SELECT * FROM cases WHERE reservation_id = %(rid)s ORDER BY updated_at DESC LIMIT 1 BY case_id"
            ") WHERE status != 'closed' ORDER BY updated_at DESC LIMIT 1",
            {"rid": reservation_id},
        )
    cid = existing[0]["case_id"] if existing else (case_id or f"cas-{uuid.uuid4().hex[:10]}")

    media_urls: list[str] = []
    for f in files:
        raw = await f.read()
        media_urls.append(store_media_bytes(raw, f.filename or "upload.bin", f.content_type or "application/octet-stream"))

    if not existing:
        insert_rows("cases", [[
            cid, unit_id, reservation_id, [], guest_name, language,
            "guest_app", caption[:90] or f"Guest {input_mode} report", "Medium", 55.0,
            "intake", 0.0, "unit", 0, None, "", now, now, None
        ]])
    else:
        c = existing[0]
        next_status = (
            "analyzing_agents"
            if c["status"] in {"ai_self_service_attempt", "self_resolved", "awaiting_guest_confirmation", "awaiting_guest_input", "awaiting_landlord_decision"}
            else c["status"]
        )
        insert_rows("cases", [[
            c["case_id"], c["unit_id"], c["reservation_id"], c["impacted_reservation_ids"],
            c["guest_name"], c["preferred_language"], c["source_channel"], c["title"],
            c["urgency"], c["urgency_score"], next_status, c["accuracy_score"], c["root_cause_type"],
            c["owner_consent_required"], c["owner_consent_at"], c["selected_option_id"],
            c["created_at"], now, c["closed_at"],
        ]])

    insert_rows("guest_interactions", [[
        interaction_id, cid, reservation_id, "guest", input_mode, language,
        caption, caption, "", "{}", media_urls, 0, now
    ]])
    insert_rows("case_events_log", [[
        f"evt-{uuid.uuid4().hex[:10]}", cid, "guest", reservation_id,
        f"guest_media_{input_mode}", "", f"Uploaded {len(media_urls)} {input_mode} file(s)",
        json.dumps({"media_urls": media_urls}), now
    ]])
    trigger_agents(cid)
    return {"case_id": cid, "interaction_id": interaction_id, "media_urls": media_urls}


@router.get("/guest/poll")
def poll_guest(case_id: str, since: str | None = None):
    params = {"cid": case_id}
    where_since = ""
    if since:
        where_since = "AND created_at > parseDateTime64BestEffort(%(since)s)"
        params["since"] = since

    messages = query_dicts(
        f"SELECT * FROM guest_interactions WHERE case_id = %(cid)s {where_since} ORDER BY created_at ASC",
        params,
    )
    cases = query_dicts("SELECT case_id, status, updated_at FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1", {"cid": case_id})
    return {
        "case": cases[0] if cases else None,
        "messages": messages,
    }


@router.post("/cases/{case_id}/guest-confirm")
def guest_confirm(case_id: str, req: GuestConfirmRequest):
    rows = query_dicts("SELECT * FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1", {"cid": case_id})
    if not rows:
        raise HTTPException(status_code=404, detail="Case not found")
    c = rows[0]
    now = datetime.now(timezone.utc)

    if req.confirmed_fixed:
        target = "self_resolved" if c["status"] == "ai_self_service_attempt" else "closed"
        validate_case_transition(c["status"], target)
        closed_at = now
    else:
        target = "analyzing_agents"
        validate_case_transition(c["status"], target)
        closed_at = None

    insert_rows("cases", [[
        c["case_id"], c["unit_id"], c["reservation_id"], c["impacted_reservation_ids"],
        c["guest_name"], c["preferred_language"], c["source_channel"], c["title"],
        c["urgency"], c["urgency_score"], target, c["accuracy_score"], c["root_cause_type"],
        c["owner_consent_required"], c["owner_consent_at"], c["selected_option_id"],
        c["created_at"], now, closed_at,
    ]])
    if req.note:
        insert_rows("guest_interactions", [[
            f"int-{uuid.uuid4().hex[:10]}", case_id, c["reservation_id"], "guest", "text",
            c["preferred_language"], req.note, req.note, "", "{}", [], 1 if req.confirmed_fixed else 0, now
        ]])
    insert_rows("case_events_log", [[
        f"evt-{uuid.uuid4().hex[:10]}", case_id, "guest", c["reservation_id"],
        "guest_confirmation", "", f"confirmed_fixed={req.confirmed_fixed}", json.dumps({"note": req.note}), now
    ]])
    if target == "analyzing_agents":
        trigger_agents(case_id)
    return {"case_id": case_id, "status": target}
