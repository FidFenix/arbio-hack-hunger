"""Agent 4: ResourceReasoningAssignAgent — Grounded ClickHouse lookup + Tavily fallback + reasoning."""
from __future__ import annotations

from typing import Any

from agents.tools.clickhouse_tools import score_people_from_clickhouse
from agents.tools.tavily_search import search_external_specialists


def run_resource_assignment(
    city: str,
    issue_text: str,
    language: str = "en",
    due_at: str = "2026-11-28T13:00:00+01:00",
) -> dict[str, Any]:
    lower = issue_text.lower()
    keywords: list[str] = []
    trade = "handyman"
    if any(w in lower for w in ("boiler", "f.28", "heating", "hot water")):
        keywords, trade = ["heating", "boiler", "plumbing"], "gas boiler heating repair"
    elif any(w in lower for w in ("bed bug", "pest", "bites")):
        keywords, trade = ["pest", "bed bug"], "pest control bed bugs"
    elif any(w in lower for w in ("electric", "washing machine", "wifi", "router")):
        keywords, trade = ["electric", "appliance"], "electrician appliance repair"
    else:
        keywords, trade = ["field", "property", "clean"], "property maintenance"

    candidates = score_people_from_clickhouse(city=city, required_keywords=keywords, language=language)
    assigned: list[dict[str, Any]] = []
    evidence_refs: list[str] = []

    if candidates and candidates[0]["base_score"] >= 55.0:
        for p in candidates[:2]:
            source = "partner" if p.get("person_type") in {"Technician", "Cleaner"} else "internal"
            assigned.append({
                "person_id": p["person_id"],
                "name": p["name"],
                "role": p.get("person_type") or "Employee",
                "source": source,
                "expertise": p.get("description") or (", ".join(p.get("experience_tags") or []) or None),
                "due_at": due_at,
                "contact_ref": p.get("contacts_json") or "",
                "assignment_reason": f"ClickHouse match score {p['base_score']} (active_jobs={p['active_jobs']}; shift={p.get('shift_availability', '')}).",
            })
            evidence_refs.append(f"person:{p['person_id']}")
    else:
        # Fallback to Tavily online search when no ClickHouse person is available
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

    return {
        "assigned_people": assigned,
        "used_tavily": any(p["source"] == "external_web_tavily" for p in assigned),
        "evidence_refs": evidence_refs,
    }
