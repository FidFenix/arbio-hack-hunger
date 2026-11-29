"""Agent 2: AutonomyConfidenceJudgeAgent — Independent >95% accuracy & no-field-worker gate."""
from __future__ import annotations

from typing import Any


def evaluate_autonomy_gate(intake_result: dict[str, Any]) -> dict[str, Any]:
    """Computes independent accuracy_score (0-100) and requires_field_worker boolean.

    Strict Rule: Autonomous reply allowed IF AND ONLY IF:
        accuracy_score > 95.0 AND requires_field_worker == False
    """
    safety_cues = intake_result.get("safety_cues") or []
    physical_cues = intake_result.get("physical_cues") or []
    conflicts = intake_result.get("truth_conflicts") or []
    draft_reply = (intake_result.get("draft_self_service_reply") or "").strip()

    requires_field_worker = bool(physical_cues or safety_cues or conflicts)

    # 3-part rubric: Live Truth Alignment (40%), Safety Clearance (30%), Zero Physical Action (30%)
    truth_score = 40.0 if (not conflicts and draft_reply) else 10.0
    safety_score = 30.0 if not safety_cues else 0.0
    zero_phys_score = 30.0 if not requires_field_worker else 0.0
    accuracy_score = round(truth_score + safety_score + zero_phys_score, 1)

    can_auto_resolve = (accuracy_score > 95.0) and (not requires_field_worker)
    reason = (
        f"Approved autonomous reply (accuracy={accuracy_score}%, requires_field_worker=False)"
        if can_auto_resolve
        else f"Blocked autonomous reply (accuracy={accuracy_score}%, requires_field_worker={requires_field_worker}, "
        f"safety={safety_cues}, physical={physical_cues}, conflicts={conflicts})"
    )
    return {
        "accuracy_score": accuracy_score,
        "requires_field_worker": requires_field_worker,
        "can_auto_resolve": can_auto_resolve,
        "reason": reason,
    }
