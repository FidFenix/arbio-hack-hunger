"""Strict case state machine & multi-dispatch rollup rules."""
from __future__ import annotations

from backend.models.schemas import CaseStatus, DispatchStatus

ALLOWED_CASE_TRANSITIONS: dict[CaseStatus, set[CaseStatus]] = {
    "intake": {"ai_self_service_attempt", "analyzing_agents", "awaiting_guest_input", "dispatched"},
    "ai_self_service_attempt": {"self_resolved", "analyzing_agents"},
    "self_resolved": {"analyzing_agents"},
    "analyzing_agents": {"awaiting_landlord_decision", "awaiting_guest_input", "ai_self_service_attempt", "dispatched"},
    "awaiting_guest_input": {"analyzing_agents", "awaiting_landlord_decision", "dispatched", "closed"},
    "awaiting_landlord_decision": {"analyzing_agents", "awaiting_guest_input", "dispatched", "awaiting_guest_confirmation"},
    "dispatched": {"in_progress_field", "analyzing_agents"},
    "in_progress_field": {"analyzing_agents", "awaiting_guest_confirmation"},
    "awaiting_guest_confirmation": {"closed", "analyzing_agents"},
    "closed": set(),
}


def validate_case_transition(current: CaseStatus, target: CaseStatus) -> None:
    if current == target:
        return
    allowed = ALLOWED_CASE_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise ValueError(f"Invalid case transition: {current} -> {target} (allowed: {sorted(allowed)})")


def evaluate_multi_dispatch_rollup(dispatch_statuses: list[DispatchStatus]) -> CaseStatus | None:
    """Apply B-2 Multi-Dispatch Rollup Rule.

    - Any single 'blocked' dispatch -> immediately transition parent case to 'analyzing_agents'.
    - All required dispatches 'fixed' -> transition parent case to 'awaiting_guest_confirmation'.
    - Any dispatch 'en_route' / 'in_apartment' / 'parts_ordered' -> 'in_progress_field'.
    """
    if not dispatch_statuses:
        return None
    if any(s == "blocked" for s in dispatch_statuses):
        return "analyzing_agents"
    if all(s == "fixed" for s in dispatch_statuses):
        return "awaiting_guest_confirmation"
    if any(s in {"en_route", "in_apartment", "parts_ordered", "fixed"} for s in dispatch_statuses):
        return "in_progress_field"
    return "dispatched"
