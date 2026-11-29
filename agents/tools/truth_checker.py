"""Truth-checker guardrail: cross-checks knowledge_base against live equipment & repair records."""
from __future__ import annotations

import json
from typing import Any


def check_truth_conflicts(unit_context: dict[str, Any], issue_text: str) -> list[str]:
    conflicts: list[str] = []
    unit = unit_context.get("unit") or {}
    equipment_blob = (unit.get("equipment_json") or "").lower()
    issue_lower = issue_text.lower()

    if "washing machine" in issue_lower or "washer" in issue_lower:
        if "out_of_order" in equipment_blob or "not_started" in json.dumps(unit_context.get("external_signals", [])).lower():
            conflicts.append("Washing machine is out_of_order / awaiting repair part — do NOT claim it is available.")
    if "wifi" in issue_lower or "wi-fi" in issue_lower or "router" in issue_lower:
        if "fritz!box" in equipment_blob:
            conflicts.append("Router replaced with FRITZ!Box 5590 Fiber — do NOT reference stale Vodafone Station KB.")
    return conflicts
