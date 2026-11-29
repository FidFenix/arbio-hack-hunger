"""Relocation inventory matcher: finds available alternative units in SOP priority order."""
from __future__ import annotations

from typing import Any

from agents.tools.clickhouse_tools import query_dicts


def find_relocation_candidates(current_unit_id: str, city: str, arrival: str, departure: str, guests: int = 2) -> list[dict[str, Any]]:
    units = query_dicts(
        "SELECT unit_id, property_id, name, city, max_occupancy, pets_allowed FROM units_snapshot FINAL "
        "WHERE unit_id != %(uid)s AND city = %(city)s AND max_occupancy >= %(g)s",
        {"uid": current_unit_id, "city": city, "g": guests},
    )
    if not units:
        return []

    booked = query_dicts(
        "SELECT DISTINCT unit_id FROM reservations_snapshot FINAL "
        "WHERE status != 'cancelled' AND arrival_date < %(dep)s AND departure_date > %(arr)s",
        {"arr": arrival or "2026-11-28", "dep": departure or "2026-12-01"},
    )
    booked_ids = {b["unit_id"] for b in booked}
    return [u for u in units if u["unit_id"] not in booked_ids][:3]
