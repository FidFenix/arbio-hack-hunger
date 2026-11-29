"""Agent 4: ResourceReasoningAssignAgent — Grounded ClickHouse lookup + Gemini reasoning + Tavily fallback."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from agents.tools.clickhouse_tools import find_same_building_merge_candidate, score_people_from_clickhouse
from agents.tools.gemini_client import call_gemini_json
from agents.tools.tavily_search import search_external_specialists

RESOURCE_SYSTEM_PROMPT = """You are ResourceReasoningAssignAgent for Arbio property operations.
Given a guest issue and scored staff/partner candidates from ClickHouse, pick the best 1-2 people to assign (ONLY from the provided candidate list — never invent person_ids).
Return ONLY valid JSON:
{
  "selected_person_ids": ["person_id_1"],
  "reasons": {
    "person_id_1": "1 concise sentence explaining why this person fits the issue, city, shift availability, and workload"
  },
  "agent_note": "1 short sentence summarizing the staffing decision"
}
Rules:
- Prefer specialists whose description/tags match the exact issue trade, are in the right city, and are available on the current shift/weekend.
- If no candidate is a reasonable fit, return an empty selected_person_ids list."""


def run_resource_assignment(
    city: str,
    issue_text: str,
    language: str = "en",
    due_at: str = "",
    recommended_keywords: list[str] | None = None,
    unit_id: str = "",
    case_id: str = "",
    request_created_at: Any = None,
) -> dict[str, Any]:
    if not due_at:
        due_at = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat(timespec="minutes")
    lower = issue_text.lower()
    keywords: list[str] = list(recommended_keywords or [])
    trade = "property maintenance"
    if any(w in lower for w in ("boiler", "f.28", "heating", "heater", "radiator", "thermostat", "hot water")):
        keywords = keywords or ["heating", "boiler", "plumbing"]
        trade = "gas boiler heating repair"
    elif any(w in lower for w in ("bed bug", "pest", "bites")):
        keywords = keywords or ["pest", "bed bug"]
        trade = "pest control bed bugs"
    elif any(w in lower for w in ("electric", "washing machine", "wifi", "router", "power")):
        keywords = keywords or ["electric", "appliance"]
        trade = "electrician appliance repair"
    elif any(w in lower for w in ("lock", "key", "door", "battery")):
        keywords = keywords or ["lock", "access", "handyman"]
        trade = "locksmith smart lock repair"
    elif not keywords:
        keywords, trade = ["field", "property", "clean"], "property maintenance"

    # Check if an already-assigned field worker is going to the SAME building AFTER this request date
    merge_candidate = find_same_building_merge_candidate(
        unit_id=unit_id,
        case_id=case_id,
        request_created_at=request_created_at,
        required_keywords=keywords,
    )
    if merge_candidate:
        w = dict(merge_candidate["worker"])
        w["due_at"] = merge_candidate["due_at"] or due_at
        w["assignment_reason"] = merge_candidate["reason"]
        return {
            "assigned_people": [w],
            "used_tavily": False,
            "evidence_refs": [f"person:{w.get('person_id', '')}", f"merged_dispatch:{merge_candidate['existing_dispatch_id']}"],
            "agent_note": merge_candidate["reason"],
            "merge_candidate": merge_candidate,
        }

    candidates = score_people_from_clickhouse(city=city, required_keywords=keywords, language=language)
    assigned: list[dict[str, Any]] = []
    evidence_refs: list[str] = []
    agent_note = ""

    if candidates and candidates[0]["base_score"] >= 50.0:
        cand_by_id = {c["person_id"]: c for c in candidates}
        llm_choice = call_gemini_json(
            system_prompt=RESOURCE_SYSTEM_PROMPT,
            user_payload={
                "issue": issue_text,
                "city": city,
                "language": language,
                "trade_keywords": keywords,
                "candidates": [
                    {
                        "person_id": c["person_id"],
                        "name": c["name"],
                        "type": c.get("person_type"),
                        "city": c.get("city"),
                        "languages": c.get("languages"),
                        "shift_availability": c.get("shift_availability"),
                        "description": c.get("description"),
                        "base_score": c["base_score"],
                        "active_jobs": c["active_jobs"],
                    }
                    for c in candidates[:6]
                ],
            },
            fallback={
                "selected_person_ids": [c["person_id"] for c in candidates[:2]],
                "reasons": {},
                "agent_note": f"Top ClickHouse match: {candidates[0]['name']} (score {candidates[0]['base_score']}).",
            },
        )
        chosen_ids = [pid for pid in (llm_choice.get("selected_person_ids") or []) if pid in cand_by_id][:2]
        if not chosen_ids:
            chosen_ids = [c["person_id"] for c in candidates[:2]]
        reasons = llm_choice.get("reasons") or {}
        agent_note = str(llm_choice.get("agent_note") or "")

        for pid in chosen_ids:
            p = cand_by_id[pid]
            source = "partner" if p.get("person_type") in {"Technician", "Cleaner"} else "internal"
            assigned.append({
                "person_id": p["person_id"],
                "name": p["name"],
                "role": p.get("person_type") or "Employee",
                "source": source,
                "expertise": p.get("description") or (", ".join(p.get("experience_tags") or []) or None),
                "due_at": due_at,
                "contact_ref": p.get("contacts_json") or "",
                "assignment_reason": str(
                    reasons.get(pid)
                    or f"ClickHouse match score {p['base_score']} (active_jobs={p['active_jobs']}; shift={p.get('shift_availability', '')})."
                ),
            })
            evidence_refs.append(f"person:{p['person_id']}")
    else:
        ext = search_external_specialists(trade=trade, city=city or "Berlin")
        for e in ext[:2]:
            assigned.append({
                "person_id": e["person_id"],
                "name": e["name"],
                "role": e["role"],
                "source": "external_web_tavily",
                "expertise": e.get("expertise"),
                "due_at": due_at,
                "contact_ref": e.get("contact_ref", ""),
                "assignment_reason": f"No available ClickHouse specialist — found via Tavily ({e.get('query', '')}).",
            })
            if e.get("contact_ref"):
                evidence_refs.append(f"tavily:{e['contact_ref']}")
        agent_note = f"No internal/partner specialist matched in {city}; searched external providers via Tavily."

    return {
        "assigned_people": assigned,
        "used_tavily": any(p["source"] == "external_web_tavily" for p in assigned),
        "evidence_refs": evidence_refs,
        "agent_note": agent_note,
    }
