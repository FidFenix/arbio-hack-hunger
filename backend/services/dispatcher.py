"""Creates field_dispatches rows from approved case_solutions.assigned_people[]."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.db.client import insert_rows
from backend.models.schemas import AssignedPerson


def create_dispatches_for_option(
    case_id: str,
    unit_id: str,
    solution_title: str,
    strategy: str,
    assigned_people: list[AssignedPerson],
) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    created: list[dict[str, Any]] = []
    rows = []

    for person in assigned_people:
        dispatch_id = f"dsp-{uuid.uuid4().hex[:10]}"
        people_payload = json.dumps([person.model_dump()], ensure_ascii=False)
        rows.append([
            dispatch_id,
            case_id,
            unit_id,
            person.role,
            person.role,
            people_payload,
            f"{solution_title}: {strategy}",
            person.due_at,
            person.due_at,
            "assigned",
            "",
            "",
            "",
            "",
            0.0,
            0,
            [],
            now,
            None,
        ])
        created.append({
            "dispatch_id": dispatch_id,
            "case_id": case_id,
            "person_id": person.person_id,
            "name": person.name,
            "due_at": person.due_at,
            "status": "assigned",
        })

    insert_rows("field_dispatches", rows)
    return created
