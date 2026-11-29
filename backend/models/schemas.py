"""Pydantic schemas shared across FastAPI routes, agents, and frontend clients."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

CaseStatus = Literal[
    "intake",
    "ai_self_service_attempt",
    "self_resolved",
    "analyzing_agents",
    "awaiting_guest_input",
    "awaiting_landlord_decision",
    "dispatched",
    "in_progress_field",
    "awaiting_guest_confirmation",
    "closed",
]

DispatchStatus = Literal[
    "assigned",
    "en_route",
    "in_apartment",
    "fixed",
    "blocked",
    "parts_ordered",
]


class AssignedPerson(BaseModel):
    person_id: str
    name: str
    role: str
    source: Literal["internal", "partner", "external_web_tavily"] = "internal"
    expertise: str | None = None
    due_at: str = ""
    contact_ref: str = ""
    assignment_reason: str = ""


class ScoreBreakdown(BaseModel):
    safety: float = Field(ge=0, le=100)
    speed: float = Field(ge=0, le=100)
    policy: float = Field(ge=0, le=100)
    cost: float = Field(ge=0, le=100)
    review_risk: float = Field(ge=0, le=100)
    external_penalty: float = 0.0
    memory_adjustment: float = 0.0
    total: float = Field(ge=0, le=100)


class SolutionOption(BaseModel):
    solution_id: str
    case_id: str
    trace_id: str
    rank: int = Field(ge=1, le=3)
    action_type: Literal["dispatch", "relocation", "refund", "request_info", "escalation"] = "dispatch"
    title: str
    strategy: str
    rationale: str
    estimated_cost_eur: float = 0.0
    eta: str = ""
    requires_owner_consent: bool = False
    calendar_impact: str = ""
    score_breakdown: ScoreBreakdown
    assigned_people: list[AssignedPerson] = Field(default_factory=list)
    draft_guest_msg: str = ""
    draft_owner_msg: str = ""
    is_selected: bool = False


class GuestIntakeTextRequest(BaseModel):
    reservation_id: str
    unit_id: str
    guest_name: str = ""
    language: str = "en"
    text: str
    case_id: str | None = None
    input_mode: Literal["text", "fallback_text", "voice"] = "text"


class GuestConfirmRequest(BaseModel):
    confirmed_fixed: bool
    note: str = ""


class LandlordMessageRequest(BaseModel):
    landlord_id: str = "supervisor-1"
    text: str
    input_mode: Literal["text", "voice"] = "text"
    language: str = "en"


class LandlordReanalyzeRequest(BaseModel):
    landlord_id: str = "supervisor-1"
    additional_context: str


class SelectOptionRequest(BaseModel):
    solution_id: str
    actor_id: str = "supervisor-1"
    actor_type: Literal["supervisor", "landlord"] = "landlord"
    decision_note: str = ""
    owner_consent_granted: bool = False
    override_people: list[AssignedPerson] | None = None


class DispatchStatusPatchRequest(BaseModel):
    status: DispatchStatus
    worker_id: str
    resolution_notes: str = ""
    root_cause_found: str = ""
    work_performed: str = ""
    parts_info: str = ""
    actual_cost_eur: float = 0.0
    follow_up_needed: bool = False


class DispatchMessageRequest(BaseModel):
    sender_role: Literal["field_worker", "landlord"]
    sender_name: str
    text: str
    input_mode: Literal["text", "voice"] = "text"
    media_urls: list[str] = Field(default_factory=list)
