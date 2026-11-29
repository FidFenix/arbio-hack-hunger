"""Unit tests for state machine, multi-dispatch rollup, AutonomyConfidenceJudge (>95%), and High-to-Low Ranker."""
from __future__ import annotations

import pytest

from agents.crew.autonomy_judge_agent import evaluate_autonomy_gate
from agents.crew.intake_agent import run_intake_truth_check
from agents.crew.proposal_ranker_agent import rank_top_3_solutions
from backend.services.state_machine import evaluate_multi_dispatch_rollup, validate_case_transition


def test_autonomy_judge_approves_safe_wifi_over_95():
    intake = run_intake_truth_check("What is the wifi password?", {"unit": {"equipment_json": "[]"}, "external_signals": []})
    judge = evaluate_autonomy_gate(intake)
    assert judge["accuracy_score"] > 95.0
    assert judge["requires_field_worker"] is False
    assert judge["can_auto_resolve"] is True


def test_autonomy_judge_blocks_f28_boiler_toddler():
    intake = run_intake_truth_check(
        "The boiler shows F.28 and our son is 2 years old, it is freezing.",
        {"unit": {"equipment_json": "[]"}, "external_signals": []},
    )
    judge = evaluate_autonomy_gate(intake)
    assert judge["requires_field_worker"] is True
    assert judge["can_auto_resolve"] is False


def test_multi_dispatch_rollup_rules():
    assert evaluate_multi_dispatch_rollup(["assigned", "en_route"]) == "in_progress_field"
    assert evaluate_multi_dispatch_rollup(["fixed", "in_apartment"]) == "in_progress_field"
    assert evaluate_multi_dispatch_rollup(["fixed", "fixed"]) == "awaiting_guest_confirmation"
    assert evaluate_multi_dispatch_rollup(["fixed", "blocked"]) == "analyzing_agents"


def test_state_machine_guards():
    validate_case_transition("intake", "ai_self_service_attempt")
    validate_case_transition("ai_self_service_attempt", "self_resolved")
    validate_case_transition("ai_self_service_attempt", "analyzing_agents")
    validate_case_transition("awaiting_landlord_decision", "analyzing_agents")
    with pytest.raises(ValueError):
        validate_case_transition("closed", "intake")


def test_high_to_low_ranking_order_and_safety_boost():
    candidates = [
        {
            "action_type": "refund",
            "title": "Cheap refund",
            "estimated_cost_eur": 50.0,
            "assigned_people": [],
            "sub_scores": {"safety": 50, "speed": 60, "policy": 90, "cost": 95, "review_risk": 50},
        },
        {
            "action_type": "relocation",
            "title": "Safe relocation",
            "estimated_cost_eur": 300.0,
            "assigned_people": [],
            "sub_scores": {"safety": 98, "speed": 88, "policy": 85, "cost": 55, "review_risk": 95},
        },
        {
            "action_type": "dispatch",
            "title": "Emergency repair (Tavily)",
            "estimated_cost_eur": 250.0,
            "assigned_people": [{"source": "external_web_tavily", "name": "24h Boiler Berlin"}],
            "sub_scores": {"safety": 90, "speed": 95, "policy": 85, "cost": 70, "review_risk": 85},
        },
    ]
    top3 = rank_top_3_solutions("cas-1", "trc-1", candidates, has_safety_cues=True)
    assert [o["rank"] for o in top3] == [1, 2, 3]
    assert top3[0]["final_score"] >= top3[1]["final_score"] >= top3[2]["final_score"]
    assert top3[0]["action_type"] == "relocation"  # safety boost wins for vulnerable guest
