"""Agent 5: ProposalRankerAgent — High-to-Low multi-criteria scoring, tie-break & Top-3 diversity."""
from __future__ import annotations

import uuid
from typing import Any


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
        w_safety * scores["safety"]
        + w_speed * scores["speed"]
        + w_policy * scores["policy"]
        + w_cost * scores["cost"]
        + w_review * scores["review_risk"]
    )
    ext_penalty = 5.0 if uses_tavily else 0.0
    mem_adj = max(-5.0, min(5.0, memory_adjustment))
    total = round(max(0.0, min(100.0, raw - ext_penalty + mem_adj)), 1)
    return {
        **scores,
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

    # Strict High-to-Low sort with deterministic safety-first tie-breaker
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

    # Strategy diversity guard: pick top 3 distinct action_type/strategy buckets when available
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
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    has_safety = bool(intake_result.get("safety_cues"))
    people = resource_result.get("assigned_people") or []
    reloc = context_policy.get("relocation_units") or []
    owner_limit = context_policy.get("owner_budget_limit_eur", 250.0)

    candidates = [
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
            "draft_guest_msg": "We have arranged an urgent specialist visit and will keep you updated every step of the way.",
            "sub_scores": {"safety": 90, "speed": 95, "policy": 85, "cost": 70, "review_risk": 85},
        },
        {
            "action_type": "relocation",
            "title": f"Proactive relocation to {reloc[0]['name'] if reloc else 'partner hotel'} + scheduled repair",
            "strategy": "Move guest to a verified ready apartment/hotel today and schedule weekday repair.",
            "rationale": "Guarantees immediate comfort/safety for vulnerable guests and avoids 1-2 star review risk.",
            "estimated_cost_eur": 320.0,
            "eta": "Today 11:30",
            "requires_owner_consent": True,
            "calendar_impact": "Block current unit until repaired",
            "assigned_people": people[:1],
            "draft_guest_msg": "To make sure you are completely comfortable right away, we can move you to an alternative apartment today.",
            "sub_scores": {"safety": 98, "speed": 88, "policy": 80, "cost": 55, "review_risk": 95},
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
        {
            "action_type": "request_info",
            "title": "Ask guest for diagnostic photo/video before dispatch",
            "strategy": "Request a quick close-up photo or video in chat to confirm exact error code/part before sending a specialist.",
            "rationale": "Prevents wasted technician call-out when exact fault code is unconfirmed.",
            "estimated_cost_eur": 0.0,
            "eta": "Immediate chat message",
            "requires_owner_consent": False,
            "calendar_impact": "None",
            "assigned_people": [],
            "draft_guest_msg": "Could you please share a quick photo or short video of the display/area so we bring the exact right part?",
            "sub_scores": {"safety": 45 if has_safety else 78, "speed": 60, "policy": 95, "cost": 100, "review_risk": 55},
        },
    ]

    ruled_out = [
        {"option": "Autonomous self-service close", "reason": "Blocked by AutonomyConfidenceJudgeAgent (<=95% accuracy or field worker required)."}
    ]
    top_3 = rank_top_3_solutions(case_row["case_id"], trace_id, candidates, has_safety_cues=has_safety)
    return top_3, ruled_out
