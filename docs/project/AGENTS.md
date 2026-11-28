# Arbio · Multi-Agent System Design & Orchestrator Workflow (`AGENTS.md`)

> **Objective:** *Fix the guest's problem without a person if you can. When you cannot, take the grunt work off the person who steps in—evaluating every viable path, auto-assigning the right people from ClickHouse, and ranking the **best 3 proposals** with full reasoning traceability.*

This document defines the **Orchestrator Agent**, the **9 specialized agents**, the **multi-criteria Decision Evaluator & Ranker**, and the **reactive re-evaluation workflow** implemented in `agents/` using **`google-adk`** + **`google-genai`** on **GCP Cloud Run**.

---

## 1. Orchestrator Architecture & End-to-End Workflow

The `OrchestratorAgent` coordinates a **staged `google-adk` pipeline** (`SequentialAgent` wrapping `ParallelAgent` fan-outs) so independent investigations run concurrently while evaluation and ranking happen with complete context:

```mermaid
flowchart TD
    Trigger["Trigger<br/>1. Guest Voice/Text Intake (cases.status='intake')<br/>2. BorderCaseWatcher Alert (15s scan)<br/>3. Mid-Case Re-Evaluation (new guest msg / field 'blocked')"]
    Trigger --> Orch["OrchestratorAgent (Workflow Coordinator)<br/>Optimistic claim in ClickHouse + trace_id init"]

    Orch --> Stage1["Stage 1 · Sequential Gate<br/>1. IntakeAndLanguageAgent (NLU + Entities)<br/>2. TruthCheckSelfServiceAgent (KB vs. Live DB)"]

    Stage1 -->|"Safe & Verified Self-Fix"| AutoClose["Persist self_resolved + agent_reasoning_traces<br/>→ Reply to Guest (TTS/Text) + Surface in Landlord Tab 3"]
    Stage1 -->|"Needs Physical Fix, Move,<br/>Consent, or Compensation"| FanOut

    subgraph FanOut["Stage 2 · Parallel Investigation (google-adk ParallelAgent)"]
        A3["CrossStayMemoryAgent<br/>Threads, emails, locks, prior stays"]
        A4["PolicyOwnershipSLAAgent<br/>Unit vs. Building, SLA, budget/consent"]
        A5["RelocationInventoryAgent<br/>Available units & hotel fallback"]
        A6["ResourceReasoningAssignAgent<br/>Queries ClickHouse people_snapshot + reasons<br/>over skills, workload, language & owner rules"]
    end

    FanOut --> Gen["Stage 3A · SolutionGeneratorAgent<br/>Synthesizes 4–6 candidate strategies<br/>with assigned_people[], cost, ETA & drafts"]
    Gen --> Eval["Stage 3B · DecisionEvaluatorRankerAgent<br/>Scores feasibility + weighted rubric,<br/>rules out invalid paths, selects Top 3"]

    Eval --> Persist["Write to ClickHouse:<br/>• case_solutions (rank 1..3)<br/>• agent_reasoning_traces (thinking_summary + evidence)<br/>• cases.status = 'awaiting_landlord_decision'"]
    Persist --> Tab1["Landlord Dashboard Tab 1 (3s poll)"]
```

---

## 2. Agent Roster (9 Specialized Agents + Orchestrator)

### 0. `OrchestratorAgent` (`agents/main.py` — `google-adk` Coordinator)
* **Role:** Owns the lifecycle of every case from `intake` / `analyzing_agents` to `awaiting_landlord_decision` (or `self_resolved`).
* **Responsibilities:**
  * Claims pending cases optimistically in ClickHouse (`worker_id` + `±10%` jitter) so multiple Cloud Run replicas never duplicate work.
  * Initializes a `trace_id` and collects structured `agent_steps[]` from every sub-agent.
  * Enforces stage timeouts (e.g., if an external signal query lags, proceeds with partial context and flags the gap in `thinking_summary`).
  * Triggers **reactive re-evaluation** whenever a new `guest_interactions` row arrives mid-case or a field worker marks a dispatch `blocked`.

---

### Stage 1 · Intake & Autonomous Self-Service Gate

#### 1. `IntakeAndLanguageAgent` (`agents/crew/intake_agent.py`)
* **Input:** Raw voice audio (via STT) or text fallback (`en`, `de`, `fr`, `it`, `es`) + `reservation_id` / `unit_id`.
* **Outputs:**
  * Normalized English summary (`text_en`) + preserved native transcript (`raw_or_transcript_native`).
  * Structured entities: `issue_category` (`heating`, `lockout`, `wifi`, `pests`, `mould`, `cleanliness`, `double_booking`, `billing`), `affected_equipment`, `safety_cues` (`toddler`, `asthma`, `gas_smell`, `midnight_lockout`), and `guest_intent` (`fix`, `move`, `refund`, `info`).

#### 2. `TruthCheckSelfServiceAgent` (`agents/tools/truth_checker.py`)
* **Role:** Enforces *"Fix without a person if you can"*—without ever hallucinating or repeating stale KB advice.
* **Logic:** Cross-checks `knowledge` entries against live `units_snapshot.equipmentAndAmenities`, `cleaning_and_repairs`, and unread `emails`:
  * *Example:* Never tells a guest to restart a `Vodafone Station` when `cleaning_and_repairs` shows it was replaced by a `FRITZ!Box 5590 Fiber`, and never claims a washing machine works when marked `out_of_order`.
* **Routing:** If verified safe and self-resolvable (Wi-Fi password, valid door code, Sunday shop rules, luggage drop), replies in `preferredLanguage` (TTS + text) and logs `self_resolved` (visible in **Landlord Tab 3**). Otherwise, escalates to Stage 2.

---

### Stage 2 · Parallel Specialist Investigation (`ParallelAgent`)

#### 3. `CrossStayMemoryAgent` (`agents/crew/context_memory_agent.py`)
* **Data Sources:** `guest_interactions` (before/during/after), `reservations_snapshot`, `smart_locks`, `emails` (matched by building address/owner), and chronological unit history.
* **What it catches:**
  * Precursor patterns across stays (e.g., *"itchy bed sheets / red spots"* 9 days before a bed-bug complaint in `Stadtbahn Studio`, or recurring `F.28` boiler failures in `Lindenhof Loft 31`, or prior mould treatments in `Lindenhof Garden Flat 02`).
  * Unread building-level ops notices (e.g., `Hausverwaltung` central heating pump maintenance `08:00–16:00` or monthly door-code rotation `8124#`).

#### 4. `PolicyOwnershipSLAAgent` (`agents/crew/policy_sop_agent.py`)
* **Data Sources:** `HOW_WE_WORK.md` rules, unit ownership metadata, `cases` urgency rules.
* **Outputs:**
  * `root_cause_type`: `unit` (PM/Owner) vs. `building` (`Hausverwaltung` common system) vs. `calendar` (Ops/OTA).
  * `sla_tier`: `Urgent` (immediate), `High` (`≤ 2h`), `Medium` (same working day), `Low` (`≤ 24h`).
  * `requires_owner_consent` (`true/false`) based on repair budget thresholds or physical unit modifications.
  * Compensation guardrails (*fix first, compensate second*; authority limits for `Guest Comm` vs. `Guest Experience` vs. Finance).

#### 5. `RelocationInventoryAgent` (`agents/tools/calendar_matcher.py`)
* **Data Sources:** `units_snapshot`, `reservations_snapshot`.
* **Outputs:** Ranked list of viable alternative units in strict SOP order:
  1. Same building & same unit type
  2. Same building & equal/better category
  3. Nearby in portfolio & same category
  4. Anywhere in city (or partner hotel bridge if portfolio occupancy is 100%)
* Enforces guest capacity, toddler/crib, and pet constraints before proposing any move.

#### 6. `ResourceReasoningAssignAgent` (`agents/crew/resource_agent.py` + `agents/tools/clickhouse_tools.py`)
* **Role:** Reasons over the **exact guest issue, building/owner constraints, and live ClickHouse workforce data** to select—and justify—the best person(s) and external partners to fix the problem.
* **Two-Step Grounded Reasoning (Tool + LLM):**
  1. **Grounded ClickHouse Lookup (`< 10 ms` tool call):** Queries `people_snapshot` (seeded from `people.json`) joined with active `field_dispatches` to retrieve all real candidates in the target city with their `shift_availability`, current open job count, `experience_tags[]`, and `languages[]`—preventing any hallucinated names or schedules:
     $$\text{BaseScore} = 0.35 \cdot \text{city\_match} + 0.30 \cdot \text{shift\_available} + 0.20 \cdot \text{experience\_match} + 0.15 \cdot \text{language\_match}$$
  2. **Contextual Assignment Reasoning (LLM step):** Evaluates the top-scoring candidates against the **specific nuances of the guest's problem**:
     * **Technical & SOP fit:** Distinguishes a boiler `F.28` fault (`Haustechnik Kowalczyk`) from an electrical trip (`ElektroBlitz Berlin`), plumbing (`Installateur Wagner`), or pest infestation (`Schädlingsfrei Wien`), plus owner-entry rules (e.g., *owner `Herbert Lechner` requires `Katharina Gruber` / `Stefan Huber` to enter with him per `kne-5a470477d5d1`*).
     * **Live workload & ETA trade-off:** Checks if the top-ranked person already has active `in_apartment` jobs and shifts to an available backup (e.g., `Sophie Wendt` over `Jonas Albrecht`).
     * **Time-of-day & language fit:** Routes `23:00–07:00` lockouts to night-phone staff (`Marek Nowak`) and prioritizes shared guest/technician languages (`de`, `en`, `pl`, `hr`, `it`, `fr`, `es`, `tr`).
* **Output:** Populates `assigned_people[]` per candidate strategy as structured objects (`{person_id, name, role, expertise, due_at, assignment_reason}`)—where `expertise` is pulled from `people_snapshot.experience_tags[]` when available (nullable if absent) and `due_at` is derived from the SLA/check-in deadline—**plus** a human-readable **assignment rationale** recorded in `agent_reasoning_traces.agent_steps[]` so the Supervisor/Landlord on **Tab 1** sees *who* is assigned, their *expertise*, their *due time*, and *why* (with a manual override dropdown if needed).

---

### Stage 3 · Solution Generation, Evaluation & Top-3 Ranking (`SequentialAgent`)

#### 7. `SolutionGeneratorAgent` (`agents/crew/synthesizer_agent.py`)
* **Role:** Combines Stage 2 findings into **4–6 distinct, concrete candidate options** spanning different operational levers:
  1. **Immediate Containment / Emergency Dispatch** (e.g., emergency technician today + temporary electric heater bridge)
  2. **Proactive Relocation / Hotel Bridge** (move guest tonight + schedule standard-rate repair)
  3. **Scheduled Standard Fix + Partial Refund / Goodwill** (weekday technician + proactive compensation)
  4. **Building / Owner / OTA Escalation** (when `Hausverwaltung` or Expedia/Airbnb owns the root cause)
  5. **Autonomous Pre-emptive Action** (for low-risk border cases like battery swap before `23:30` arrival)
* Every candidate includes `assigned_people[]` (`person_id`, `name`, `role`, `expertise`, `due_at`), `estimated_cost_eur`, `eta`, `requires_owner_consent`, `calendar_impact`, and pre-drafted multilingual guest & owner messages.

#### 8. `DecisionEvaluatorRankerAgent` (`agents/crew/evaluator_ranker_agent.py`)
* **Role:** The **evaluation and decision-ranking gate** that inspects all generated candidates, eliminates invalid paths, scores each viable option on a transparent rubric, and selects the **Top 3** (`rank 1..3`) for the Supervisor/Landlord.
* **Hard Feasibility Filters (Rule-Out Gate):**
  * Rejects options violating hard constraints (e.g., dispatching a unit plumber when `Hausverwaltung` email proves a building-wide outage; recommending a self-reset the guest already failed twice; proposing a unit move that fails pet/capacity rules or overlaps a `paid` booking).
  * Every rejected candidate is logged in `ruled_out_options[]` with its exact reason so the landlord sees *why* it was excluded.
* **Weighted Evaluation Rubric (0–100 Score):**

| Criterion | Weight | What It Measures |
|---|---|---|
| **Safety & Guest Wellbeing** | **35%** | Protects vulnerable guests (toddlers, asthma, midnight lockouts, mould/pests) |
| **Speed to Containment / SLA** | **25%** | Time until guest is warm, inside, connected, or relocated relative to SLA |
| **Policy & Consent Compliance** | **15%** | Adheres to `HOW_WE_WORK.md`, owner consent gates, and `Hausverwaltung` boundaries |
| **Cost Efficiency** | **15%** | Balances weekend/emergency call-out surcharges vs. weekday rates and refund exposure |
| **Review & Churn Risk Mitigation** | **10%** | Likelihood of preventing cancellation, chargeback, or 1–2★ review before deadline |

* **Output:** Writes the **Top 3 ranked solutions** to `case_solutions` (`rank 1, 2, 3` with `score_breakdown` and `rationale`) and writes the complete `thinking_summary`, `agent_steps[]`, `evidence_refs[]`, and `ruled_out_options[]` to `agent_reasoning_traces`.

---

### Background Proactive Agent

#### 9. `BorderCaseWatcherAgent` (`agents/crew/border_watcher.py` — 15s Loop)
* **Role:** Scans ClickHouse every 15 seconds for silent risks before guests complain:
  * `smart_locks.batteryLevel <= 15%` + same-day/night arrival (`Lindenhof 11` at `9%`, `23:30` arrival)
  * Double bookings (`paid` overlapping reservations in `Kanalblick Work and Stay`)
  * Unlinked unread ops emails (heating outage, door-code rotation `8124#`)
  * Cross-stay chronic unit keywords (`itchy sheets` → bed bugs)
  * Expiring review-window compensation promises (`Owen Garrity`)
  * Delayed cleaner turnovers vs. early check-ins (`Emma Berger`)
* **Routing:** Feeds detected signals directly into `OrchestratorAgent` (skipping Stage 1 voice/text NLU). Low-risk pre-emptive fixes (e.g., automated door-code push or battery swap dispatch) can route to **Tab 3 (Auto-Resolved)**; high-impact decisions (double booking relocation, over-budget repair) route to **Tab 1**.

---

## 3. Worked Evaluation Example (`F.28` Boiler Failure · `Lindenhof Loft 31`)

**Context:** Guest speaks in German/English at 19:30 (*"No heating or hot water, boiler shows F.28, our 2-year-old son is cold"*). `CrossStayMemoryAgent` links unread email `9acba215` + prior Nov 11 `F.28` repair; `PolicyOwnershipSLAAgent` marks `Urgent` + `requires_owner_consent=true` (above threshold); `ResourceReasoningAssignAgent` queries `people_snapshot` + active dispatches and reasons that `Haustechnik Kowalczyk` (`de/pl`, boiler specialist, available tonight) + `Jonas Albrecht` (`Property Management DE`, free capacity) are the optimal pair.

| Candidate Option | Safety (35%) | Speed (25%) | Policy (15%) | Cost (15%) | Review Risk (10%) | Total Score | Rank / Outcome |
|---|---|---|---|---|---|---|---|
| **Emergency tech tonight + electric heater bridge** | 90 | 95 | 85 | 70 | 85 | **87.0** | **Rank 1 (Recommended)** |
| **Proactive move to equal/better unit tonight + Monday repair** | 98 | 88 | 80 | 55 | 95 | **86.1** | **Rank 2** |
| **Deliver 2nd heater tonight + Monday 08:00 tech + 30% refund** | 65 | 70 | 90 | 85 | 50 | **71.5** | **Rank 3** |
| *Autonomous boiler reset guide via chat* | — | — | — | — | — | *Ruled Out* | Guest already confirmed reset failed twice |

---

## 4. Reactive Mid-Case Re-Evaluation Workflow

Cases are **not static** after the landlord picks an option on Tab 1:
1. **New Guest Message (`guest_interactions`):** If the guest reports worsening conditions (e.g., *"still no heat at 21:00"* or *"now smelling gas"*), the `OrchestratorAgent` re-runs Stage 2 + Stage 3 with the updated thread and posts refreshed Top-3 mitigation cards to **Tab 1**.
2. **Field Blocker (`field_dispatches.status = 'blocked'`):** When a technician/cleaner taps `blocked` in the **Field Worker Portal** (e.g., *"part unavailable until Monday"* or *"tenant denied access"*), FastAPI transitions the case back to `analyzing_agents`, triggering the `OrchestratorAgent` to generate fresh Top-3 recovery options (e.g., hotel move + Monday reschedule) for **Tab 1**.
3. **External Signal Arrival (`external_signals`):** If a new `Hausverwaltung` email or overlapping Expedia booking arrives mid-case, `BorderCaseWatcherAgent` attaches it to the active `case_id` and triggers re-evaluation.
