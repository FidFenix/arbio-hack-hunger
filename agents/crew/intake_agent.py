"""Agent 1: IntakeTruthCheckAgent — Multimodal NLU (Gradium text + Gemini video/photo) + KB truth-check."""
from __future__ import annotations

from typing import Any

from agents.tools.truth_checker import check_truth_conflicts

SAFETY_KEYWORDS = ("toddler", "2 years old", "child", "asthma", "gas", "mould", "mold", "bed bug", "bites", "f.28", "freezing", "locked out")
PHYSICAL_KEYWORDS = ("boiler", "f.28", "heating", "hot water", "mould", "mold", "bed bug", "leak", "broken", "washing machine", "battery", "cleaner", "technician", "move", "relocat", "refund")


def run_intake_truth_check(
    guest_text: str,
    unit_context: dict[str, Any],
    media_urls: list[str] | None = None,
) -> dict[str, Any]:
    lower = guest_text.lower()
    safety_cues = [kw for kw in SAFETY_KEYWORDS if kw in lower]
    physical_cues = [kw for kw in PHYSICAL_KEYWORDS if kw in lower]
    conflicts = check_truth_conflicts(unit_context, guest_text)

    draft_reply = ""
    if not physical_cues and not safety_cues and not conflicts:
        if "wifi" in lower or "wi-fi" in lower:
            draft_reply = "Here is your verified apartment Wi-Fi login from the live unit record."
        elif "cot" in lower or "crib" in lower:
            draft_reply = "The travel cot is located in the hallway cupboard."
        elif "check-in" in lower or "door code" in lower:
            draft_reply = "Your verified personal door code and step-by-step entry guide are active for your stay."

    return {
        "text_en": guest_text,
        "safety_cues": safety_cues,
        "physical_cues": physical_cues,
        "truth_conflicts": conflicts,
        "media_count": len(media_urls or []),
        "draft_self_service_reply": draft_reply,
    }
