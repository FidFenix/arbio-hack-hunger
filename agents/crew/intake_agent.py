"""Agent 1: IntakeTruthCheckAgent — Gemini 2.5 Flash NLU + completeness check + KB truth-check."""
from __future__ import annotations

from typing import Any

from agents.media.multimodal import build_media_parts
from agents.tools.gemini_client import call_gemini_json
from agents.tools.truth_checker import check_truth_conflicts

SAFETY_KEYWORDS = (
    "toddler", "2 years old", "child", "baby", "asthma", "gas", "smoke", "fire",
    "mould", "mold", "bed bug", "bites", "f.28", "freezing", "locked out", "flood",
)
PHYSICAL_KEYWORDS = (
    "boiler", "f.28", "heating", "heater", "radiator", "thermostat", "hot water",
    "mould", "mold", "bed bug", "leak", "broken", "washing machine", "battery",
    "cleaner", "technician", "move", "relocat", "refund", "no power", "electricity",
)

INTAKE_SYSTEM_PROMPT = """You are IntakeTruthCheckAgent for Arbio short-term rental operations.
Analyze the guest conversation, apartment details, and knowledge base, and return ONLY valid JSON with these exact keys:
{
  "issue_summary": "1-sentence concise English summary of the guest's problem (incorporating anything seen/heard in attached images, videos, or audio)",
  "visual_findings": "Concise description of what you observed in any attached image/video/audio (e.g. boiler error code F.28, thermostat display, visible leak/mould/damage, or audio clue). Empty string if no media attached.",
  "safety_cues": ["list of urgent safety/health/vulnerability cues, e.g. gas smell, toddler freezing, boiler F.28, locked out; empty if none"],
  "physical_cues": ["list of physical/maintenance issues requiring inspection or repair; empty if pure info question"],
  "needs_more_info": true or false,
  "missing_details": ["list of specific diagnostic details missing before a technician can be dispatched accurately"],
  "clarifying_question": "If needs_more_info is true, write ONE friendly, concise diagnostic question in the guest's language asking for the exact missing info (e.g. symptom, thermostat/boiler display error code, or a quick photo/video). Empty string if needs_more_info is false.",
  "recommended_trade_keywords": ["2-4 lowercase skill keywords for technician lookup, e.g. heating, boiler, plumbing, electric, pest, lock, cleaning"],
  "draft_self_service_reply": "ONLY if this is a pure informational/self-service question with ZERO safety_cues, ZERO physical_cues, and answerable directly from the unit knowledge base (e.g. Wi-Fi, door code, cot location, check-out time), write the exact helpful reply in the guest's language. Otherwise empty string."
}
Rules:
- Set needs_more_info=true if the guest gave a vague report (e.g. 'I have a problem with the heater' or 'something is broken') with NO specific symptom/error code/photo AND NO urgent safety_cues.
- If there IS a safety cue (gas, flooding, freezing with child, locked out, F.28 error), set needs_more_info=false so we act immediately.
- Never hallucinate Wi-Fi passwords or door codes not present in knowledge_base."""


def run_intake_truth_check(
    guest_text: str,
    unit_context: dict[str, Any],
    media_urls: list[str] | None = None,
    interactions: list[dict[str, Any]] | None = None,
    language: str = "en",
) -> dict[str, Any]:
    lower = guest_text.lower()
    det_safety = [kw for kw in SAFETY_KEYWORDS if kw in lower]
    det_physical = [kw for kw in PHYSICAL_KEYWORDS if kw in lower]
    conflicts = check_truth_conflicts(unit_context, guest_text)

    det_draft = ""
    if not det_physical and not det_safety and not conflicts:
        if "wifi" in lower or "wi-fi" in lower:
            det_draft = "Here is your verified apartment Wi-Fi login from the live unit record."
        elif "cot" in lower or "crib" in lower:
            det_draft = "The travel cot is located in the hallway cupboard."
        elif "check-in" in lower or "door code" in lower:
            det_draft = "Your verified personal door code and step-by-step entry guide are active for your stay."

    # Heuristic fallback for vague reports if Gemini is unavailable
    word_count = len(guest_text.split())
    det_needs_info = bool(det_physical and not det_safety and word_count <= 12 and not (media_urls or []))

    fallback = {
        "issue_summary": guest_text[:140],
        "safety_cues": det_safety,
        "physical_cues": det_physical,
        "needs_more_info": det_needs_info,
        "missing_details": ["exact symptom or error code", "photo/video of the unit/display"] if det_needs_info else [],
        "clarifying_question": (
            "Could you share a bit more detail about what's happening (e.g., is it completely off, showing an error code, or making noise)? A quick photo or short video helps us fix it much faster!"
            if det_needs_info
            else ""
        ),
        "recommended_trade_keywords": [],
        "draft_self_service_reply": det_draft,
    }

    unit = unit_context.get("unit") or {}
    kb_snippets = [
        {"title": k.get("title"), "body": (k.get("body_markdown") or "")[:500]}
        for k in (unit_context.get("knowledge") or [])[:6]
    ]
    convo = [
        {"role": m.get("sender_role"), "text": m.get("text_en") or m.get("raw_or_transcript_native")}
        for m in (interactions or [])[-8:]
    ] or [{"role": "guest", "text": guest_text}]

    media_parts = build_media_parts(media_urls or []) if media_urls else []
    llm = call_gemini_json(
        system_prompt=INTAKE_SYSTEM_PROMPT,
        user_payload={
            "guest_language": language,
            "conversation": convo,
            "media_attached_count": len(media_urls or []),
            "unit": {
                "unit_id": unit.get("unit_id"),
                "name": unit.get("name"),
                "city": unit.get("city"),
                "building_part": unit.get("building_part"),
            },
            "knowledge_base": kb_snippets,
            "truth_conflicts": conflicts,
        },
        fallback=fallback,
        extra_parts=media_parts,
    )

    # Always merge deterministic safety/physical guardrails so safety cues can never be dropped
    visual_findings = str(llm.get("visual_findings") or "").strip()
    safety_cues = sorted(set(det_safety) | {str(x) for x in (llm.get("safety_cues") or []) if x})
    physical_cues = sorted(set(det_physical) | {str(x) for x in (llm.get("physical_cues") or []) if x})
    needs_more_info = bool(llm.get("needs_more_info")) and not safety_cues

    return {
        "text_en": guest_text,
        "issue_summary": str(llm.get("issue_summary") or guest_text[:140]),
        "visual_findings": visual_findings,
        "safety_cues": safety_cues,
        "physical_cues": physical_cues,
        "truth_conflicts": conflicts,
        "media_count": len(media_urls or []),
        "needs_more_info": needs_more_info,
        "missing_details": [str(x) for x in (llm.get("missing_details") or []) if x],
        "clarifying_question": str(llm.get("clarifying_question") or "").strip() if needs_more_info else "",
        "recommended_trade_keywords": [str(x).lower() for x in (llm.get("recommended_trade_keywords") or []) if x],
        "draft_self_service_reply": "" if (safety_cues or physical_cues or conflicts) else str(llm.get("draft_self_service_reply") or "").strip(),
    }
