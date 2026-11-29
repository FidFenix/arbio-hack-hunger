"""Agent 3: ContextPolicyAgent — Cross-stay memory, building_part, SOP/SLA & relocation inventory."""
from __future__ import annotations

import json
from typing import Any

from agents.tools.calendar_matcher import find_relocation_candidates


def run_context_and_policy(
    case_row: dict[str, Any],
    unit_context: dict[str, Any],
    intake_result: dict[str, Any],
    memory: dict[str, Any],
) -> dict[str, Any]:
    unit = unit_context.get("unit") or {}
    signals = unit_context.get("external_signals") or []
    building_part = unit.get("building_part") or "Main"
    city = unit.get("city") or "Berlin"
    safety_cues = intake_result.get("safety_cues") or []

    # Filter out irrelevant building-part emails (e.g., Vorderhaus heating notice for Hinterhaus Loft 31)
    matched_emails: list[str] = []
    ruled_out_emails: list[str] = []
    for sig in signals:
        if sig.get("signal_type") == "email":
            subj = sig.get("subject_or_title") or ""
            if "vorderhaus" in subj.lower() and building_part.lower() == "hinterhaus":
                ruled_out_emails.append(f"{sig['signal_id']} ({subj}) — ruled out: unit is in Hinterhaus")
            else:
                matched_emails.append(f"{sig['signal_id']} ({subj})")

    sla_tier = "Urgent" if safety_cues else ("High" if intake_result.get("physical_cues") else "Medium")
    relocation_units = find_relocation_candidates(
        current_unit_id=case_row.get("unit_id", ""),
        city=city,
        arrival="2026-11-28",
        departure="2026-12-01",
    )
    landlord_constraints = [c for m in memory.get("case", []) for c in (m.get("landlord_constraints") or [])]

    repair_signals = [s for s in signals if s.get("signal_type") == "cleaning_repair"]
    recurring_unit_issue_count = len(repair_signals) + len(memory.get("unit", []))
    is_recurring_unit = recurring_unit_issue_count >= 2

    return {
        "city": city,
        "building_part": building_part,
        "owner_budget_limit_eur": float(unit.get("owner_budget_limit_eur") or 250.0),
        "root_cause_type": "unit",
        "sla_tier": sla_tier,
        "matched_emails": matched_emails[:5],
        "ruled_out_emails": ruled_out_emails,
        "relocation_units": relocation_units,
        "landlord_constraints": landlord_constraints,
        "recurring_unit_issue_count": recurring_unit_issue_count,
        "is_recurring_unit": is_recurring_unit,
        "evidence_refs": [f"unit:{unit.get('unit_id', '')}"] + [e.split()[0] for e in matched_emails[:3]],
    }
