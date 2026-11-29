"""Agent 5: ProposalRankerAgent — Gemini 2.5 Flash tailored proposals + formal High-to-Low scoring."""
from __future__ import annotations

import uuid
from typing import Any

from agents.tools.gemini_client import call_gemini_json

PROPOSAL_SYSTEM_PROMPT = """You are ProposalRankerAgent for Arbio property operations.
You receive coordinated findings from IntakeTruthCheckAgent, ContextPolicyAgent, and ResourceReasoningAssignAgent.
Generate 3-4 distinct, concrete, issue-specific operational proposals for the Landlord to choose from, plus a concise thinking_summary.
Return ONLY valid JSON:
{
  "thinking_summary": "2-3 sentences explaining what the agents found across the guest chat, unit/emails/KB, and staff availability, and why the top option is recommended.",
  "candidates": [
    {
      "action_type": "request_info | dispatch | relocation | refund",
      "title": "Short specific title tailored to THIS exact issue",
      "strategy": "1-2 sentence concrete operational plan referencing actual unit/people/context",
      "rationale": "Why this option makes sense (or its trade-offs)",
      "estimated_cost_eur": 0,
      "eta": "e.g. Immediate chat message, Today 13:00, Tomorrow 09:00",
      "requires_owner_consent": false,
      "calendar_impact": "None or specific calendar impact",
      "use_assigned_people": true,
      "draft_guest_msg": "Polite message ready to send to the guest in their preferred language",
      "sub_scores": {"safety": 0-100, "speed": 0-100, "policy": 0-100, "cost": 0-100, "review_risk": 0-100}
    }
  ]
}
CRITICAL RULES:
- If intake.needs_more_info is true AND there are NO safety_cues:
  Make action_type="request_info" the clear Rank #1 option (high safety ~90, speed ~95, policy ~95, cost 100, review_risk ~88) using intake.clarifying_question as draft_guest_msg, and explain in thinking_summary that we don't have enough diagnostic info yet to dispatch a specialist blindly.
- If there ARE safety_cues (e.g. toddler freezing, gas, F.28 boiler failure, locked out):
  Prioritize immediate dispatch and/or relocation (high safety/speed) and score request_info low.
- Never invent people names or apartment names not provided in the input."""


def compute_final_score(
    scores: dict[str, float],
    has_safety_cues: bool,
    uses_tavily: bool = False,
    memory_adjustment: float = 0.0,
) -> dict[str, float]:
    """Implements the formal High-to-Low scoring formula from AGENTS.md."""
    w_safety = 0.45 if has_safety_cues else 0.35
    w_speed = 0.25
    w_policy = 0.15
    w_cost = 0.05 if has_safety_cues else 0.15
    w_review = 0.10

    raw = (
        w_safety * float(scores.get("safety", 70))
        + w_speed * float(scores.get("speed", 70))
        + w_policy * float(scores.get("policy", 70))
        + w_cost * float(scores.get("cost", 70))
        + w_review * float(scores.get("review_risk", 70))
    )
    ext_penalty = 5.0 if uses_tavily else 0.0
    mem_adj = max(-5.0, min(5.0, memory_adjustment))
    total = round(max(0.0, min(100.0, raw - ext_penalty + mem_adj)), 1)
    return {
        "safety": float(scores.get("safety", 70)),
        "speed": float(scores.get("speed", 70)),
        "policy": float(scores.get("policy", 70)),
        "cost": float(scores.get("cost", 70)),
        "review_risk": float(scores.get("review_risk", 70)),
        "external_penalty": ext_penalty,
        "memory_adjustment": mem_adj,
        "total": total,
    }


def rank_top_3_solutions(
    case_id: str,
    trace_id: str,
    candidates: list[dict[str, Any]],
    has_safety_cues: bool,
) -> list[dict[str, Any]]:
    """Scores, sorts strictly High-to-Low with deterministic tie-break, and enforces strategy diversity."""
    scored: list[dict[str, Any]] = []
    for c in candidates:
        uses_tavily = any(p.get("source") == "external_web_tavily" for p in (c.get("assigned_people") or []))
        sb = compute_final_score(
            scores=c["sub_scores"],
            has_safety_cues=has_safety_cues,
            uses_tavily=uses_tavily,
            memory_adjustment=float(c.get("memory_adjustment", 0.0)),
        )
        scored.append({
            **c,
            "solution_id": c.get("solution_id") or f"sol-{uuid.uuid4().hex[:8]}",
            "case_id": case_id,
            "trace_id": trace_id,
            "score_breakdown": sb,
            "final_score": sb["total"],
        })

    scored.sort(
        key=lambda o: (
            o["final_score"],
            o["score_breakdown"]["safety"],
            o["score_breakdown"]["speed"],
            o["score_breakdown"]["policy"],
            -float(o.get("estimated_cost_eur", 0.0)),
        ),
        reverse=True,
    )

    top_3: list[dict[str, Any]] = []
    seen_types: set[str] = set()
    for opt in scored:
        atype = opt.get("action_type", "dispatch")
        if atype not in seen_types:
            top_3.append(opt)
            seen_types.add(atype)
        if len(top_3) == 3:
            break
    for opt in scored:
        if len(top_3) == 3:
            break
        if opt not in top_3:
            top_3.append(opt)

    for idx, opt in enumerate(top_3, start=1):
        opt["rank"] = idx
    return top_3


def generate_and_rank_proposals(
    case_row: dict[str, Any],
    trace_id: str,
    context_policy: dict[str, Any],
    resource_result: dict[str, Any],
    intake_result: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, str]], str]:
    has_safety = bool(intake_result.get("safety_cues"))
    needs_more_info = bool(intake_result.get("needs_more_info")) and not has_safety
    people = resource_result.get("assigned_people") or []
    reloc = context_policy.get("relocation_units") or []
    owner_limit = context_policy.get("owner_budget_limit_eur", 250.0)

    fallback_candidates = [
        {
            "action_type": "request_info",
            "title": "Clarify exact issue & request diagnostic photo/video first",
            "strategy": "Ask the guest for exact symptoms, error codes, or a quick photo/video before dispatching a paid specialist.",
            "rationale": (
                f"Missing diagnostic details ({', '.join(intake_result.get('missing_details') or ['symptom/error code'])}); clarifying first prevents a wasted call-out."
                if needs_more_info
                else "Prevents wasted technician call-out when exact fault code is unconfirmed."
            ),
            "estimated_cost_eur": 0.0,
            "eta": "Immediate chat message",
            "requires_owner_consent": False,
            "calendar_impact": "None",
            "assigned_people": [],
            "draft_guest_msg": intake_result.get("clarifying_question")
            or "Could you please share a quick photo or short video of the display/area so we bring the exact right part?",
            "sub_scores": (
                {"safety": 90, "speed": 95, "policy": 95, "cost": 100, "review_risk": 88}
                if needs_more_info
                else {"safety": 45 if has_safety else 78, "speed": 60, "policy": 95, "cost": 100, "review_risk": 55}
            ),
        },
        {
            "action_type": "dispatch",
            "title": "Immediate specialist dispatch + on-site containment",
            "strategy": "Send assigned specialist & field ops immediately to resolve on site.",
            "rationale": "Fastest path to restore apartment habitability without uprooting the guest.",
            "estimated_cost_eur": 260.0 if has_safety else 140.0,
            "eta": "Today 13:00",
            "requires_owner_consent": (260.0 if has_safety else 140.0) > owner_limit or resource_result.get("used_tavily", False),
            "calendar_impact": "None if fixed today",
            "assigned_people": people,
            "draft_guest_msg": "We have arranged a specialist visit and will keep you updated every step of the way.",
            "sub_scores": (
                {"safety": 82, "speed": 78, "policy": 75, "cost": 65, "review_risk": 80}
                if needs_more_info
                else {"safety": 90, "speed": 95, "policy": 85, "cost": 70, "review_risk": 85}
            ),
        },
        {
            "action_type": "relocation",
            "title": f"Proactive relocation to {reloc[0]['name'] if reloc else 'partner hotel'} + scheduled repair",
            "strategy": "Move guest to a verified ready apartment/hotel today and schedule weekday repair.",
            "rationale": "Guarantees immediate comfort/safety and avoids negative review risk.",
            "estimated_cost_eur": 320.0,
            "eta": "Today 11:30",
            "requires_owner_consent": True,
            "calendar_impact": "Block current unit until repaired",
            "assigned_people": people[:1],
            "draft_guest_msg": "To make sure you are completely comfortable right away, we can move you to an alternative apartment today.",
            "sub_scores": (
                {"safety": 80, "speed": 70, "policy": 70, "cost": 45, "review_risk": 75}
                if needs_more_info
                else {"safety": 98, "speed": 88, "policy": 80, "cost": 55, "review_risk": 95}
            ),
        },
        {
            "action_type": "refund",
            "title": "Temporary mitigation + next business-day repair + 25% goodwill refund",
            "strategy": "Provide temporary bridge equipment today, schedule standard-rate repair, and offer 25% refund.",
            "rationale": "Lower direct repair outlay, though higher guest discomfort risk.",
            "estimated_cost_eur": 120.0,
            "eta": "Next business day 08:00",
            "requires_owner_consent": False,
            "calendar_impact": "None",
            "assigned_people": people,
            "draft_guest_msg": "We are arranging a temporary bridge today, scheduling a technician first thing, and applying a 25% goodwill gesture.",
            "sub_scores": {"safety": 65, "speed": 70, "policy": 90, "cost": 85, "review_risk": 50},
        },
    ]

    llm = call_gemini_json(
        system_prompt=PROPOSAL_SYSTEM_PROMPT,
        user_payload={
            "guest_name": case_row.get("guest_name"),
            "guest_language": case_row.get("preferred_language", "en"),
            "intake": {
                "issue_summary": intake_result.get("issue_summary"),
                "visual_findings": intake_result.get("visual_findings"),
                "safety_cues": intake_result.get("safety_cues"),
                "physical_cues": intake_result.get("physical_cues"),
                "needs_more_info": needs_more_info,
                "missing_details": intake_result.get("missing_details"),
                "clarifying_question": intake_result.get("clarifying_question"),
            },
            "context_policy": {
                "city": context_policy.get("city"),
                "building_part": context_policy.get("building_part"),
                "sla_tier": context_policy.get("sla_tier"),
                "owner_budget_limit_eur": owner_limit,
                "matched_emails": context_policy.get("matched_emails"),
                "ruled_out_emails": context_policy.get("ruled_out_emails"),
                "relocation_units": [u.get("name") for u in reloc[:3]],
                "landlord_constraints": context_policy.get("landlord_constraints"),
            },
            "resource_assignment": {
                "assigned_people": [{"name": p["name"], "role": p["role"], "reason": p.get("assignment_reason")} for p in people],
                "used_tavily": resource_result.get("used_tavily", False),
                "agent_note": resource_result.get("agent_note", ""),
            },
        },
        fallback={},
    )

    candidates: list[dict[str, Any]] = []
    if isinstance(llm.get("candidates"), list) and len(llm["candidates"]) >= 2:
        for raw_c in llm["candidates"]:
            if not isinstance(raw_c, dict) or not raw_c.get("title"):
                continue
            atype = str(raw_c.get("action_type") or "dispatch")
            use_people = bool(raw_c.get("use_assigned_people", atype != "request_info"))
            cost = float(raw_c.get("estimated_cost_eur") or 0.0)
            candidates.append({
                "action_type": atype,
                "title": str(raw_c["title"]),
                "strategy": str(raw_c.get("strategy") or ""),
                "rationale": str(raw_c.get("rationale") or ""),
                "estimated_cost_eur": cost,
                "eta": str(raw_c.get("eta") or "TBD"),
                "requires_owner_consent": bool(raw_c.get("requires_owner_consent")) or cost > owner_limit or (use_people and resource_result.get("used_tavily", False)),
                "calendar_impact": str(raw_c.get("calendar_impact") or "None"),
                "assigned_people": people if use_people else [],
                "draft_guest_msg": str(raw_c.get("draft_guest_msg") or ""),
                "sub_scores": raw_c.get("sub_scores") if isinstance(raw_c.get("sub_scores"), dict) else {"safety": 75, "speed": 75, "policy": 80, "cost": 75, "review_risk": 75},
            })

    if len(candidates) < 2:
        candidates = fallback_candidates

    ruled_out = [
        {"option": "Autonomous self-service close", "reason": "Blocked by AutonomyConfidenceJudgeAgent (<=95% accuracy or field worker required)."}
    ]
    top_3 = rank_top_3_solutions(case_row["case_id"], trace_id, candidates, has_safety_cues=has_safety)
    thinking_summary = str(llm.get("thinking_summary") or "").strip() or (
        f"SLA {context_policy['sla_tier']} in {context_policy['building_part']}; "
        f"Top-1: {top_3[0]['title']} (score {top_3[0]['final_score']})."
    )
    return top_3, ruled_out, thinking_summary
