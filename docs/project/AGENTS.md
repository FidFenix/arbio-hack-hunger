# Arbio · Multi-Agent System Design & Orchestrator Workflow (`AGENTS.md`)

> **Objective:** *Fix the guest's problem without a person if you can. When you cannot, take the grunt work off the person who steps in—evaluating every viable path, auto-assigning the right people from ClickHouse, and ranking the **best 3 proposals** with full reasoning traceability.*

This document defines the **Orchestrator Agent**, the **6 practical POC agents** (consolidating all domain capabilities with an independent **Autonomy Confidence Judge** to enforce the `> 95%` no-field-worker gate), the **multi-criteria Decision Evaluator & Ranker**, and the **reactive re-evaluation workflow** implemented in `agents/` using **`google-adk`** + **`google-genai`** on **GCP Cloud Run**.

---

## 1. Orchestrator Architecture & End-to-End Workflow

The `OrchestratorAgent` coordinates a **staged `google-adk` pipeline** (`SequentialAgent` wrapping a 2-way `ParallelAgent` fan-out) so investigation runs concurrently and Top-3 generation + ranking completes in a single structured LLM call:

```mermaid
flowchart TD
    Trigger["Trigger<br/>1. Guest Multimodal Intake: Voice / Video / Pictures / Text (cases.status='intake')<br/>2. BorderCaseWatcherAgent Alert (15s SQL scan)<br/>3. Mid-Case Re-Evaluation (guest msg / landlord context / field 'blocked')"]
    Trigger --> Orch["OrchestratorAgent (Workflow Coordinator)<br/>Reads SIMULATED_NOW + Loads agent_memory (case/unit/landlord) + trace_id init"]

    Orch --> Stage1A["Stage 1A · IntakeTruthCheckAgent<br/>Gradium Voice + Gemini Video/Photo NLU + KB Truth-Check"]
    Stage1A --> Stage1B["Stage 1B · AutonomyConfidenceJudgeAgent<br/>Independently scores accuracy (0–100%) & requires_field_worker"]

    Stage1B -->|"Accuracy > 95% AND<br/>requires_field_worker = false"| AutoTry["Autonomous Reply to Guest (ai_self_service_attempt)<br/>Guest confirms → persist self_resolved in ClickHouse (Tab 3)"]
    AutoTry -->|"Guest still has problem<br/>(full history attached)"| FanOut
    Stage1B -->|"Accuracy <= 95% OR<br/>requires_field_worker = true"| FanOut

    subgraph FanOut["Stage 2 · Parallel Investigation (google-adk ParallelAgent)"]
        A2["ContextPolicyAgent<br/>Cross-stay history, emails, building_part,<br/>SOP/SLA, owner consent & relocation units"]
        A3["ResourceReasoningAssignAgent<br/>ClickHouse people_snapshot + active dispatches<br/>+ Tavily web search fallback if none available<br/>+ LLM reasoning (expertise, workload, due_at)"]
    end

    FanOut --> Stage3["Stage 3 · ProposalRankerAgent<br/>Generates candidates, applies feasibility filters,<br/>scores rubric & outputs Top 3 + ruled_out_options[]"]

    Stage3 --> Persist["Write to ClickHouse:<br/>• case_solutions (rank 1..3 + assigned_people[])<br/>• agent_reasoning_traces (thinking_summary + evidence)<br/>• agent_memory (updated case/unit/landlord memory)<br/>• cases.status = 'awaiting_landlord_decision'"]
    Persist --> Tab1["Landlord Dashboard Tab 1 (3s poll)"]
```

---

## 2. Agent Roster (6 Practical POC Agents + Orchestrator)

### 0. `OrchestratorAgent` (`agents/main.py` — `google-adk` Coordinator)
* **Role:** Owns the lifecycle of every case from `intake` / `analyzing_agents` to `awaiting_landlord_decision` (or `self_resolved`), including **persistent Agent Memory hydration & writeback**.
* **Responsibilities:**
  * Evaluates all shifts, check-in deadlines, and email dates against `SIMULATED_NOW` (e.g., `2026-11-28T09:15:00+01:00` for dataset demos; falls back to wall-clock UTC in production).
  * **Hydrates Agent Memory (`agents/tools/memory_store.py`):** Before invoking Stage 1–3, loads both **Short-Term Case Working Memory** (`case_id`) and **Long-Term Episodic Memory** (`unit_id`, `landlord_id`, `guest_id`) from ClickHouse `agent_memory` into the `google-adk` session state.
  * **Live Progress Callbacks (`google-adk`):** Registers `before_agent_callback` / `after_agent_callback` and `before_tool_callback` / `after_tool_callback` hooks that emit lightweight `agent_step_started` / `agent_step_completed` rows (agent name, status, 1-line live finding) into ClickHouse `case_events_log`—streamed in real time via SSE (`GET /api/v1/cases/{id}/progress/stream`) to the Landlord's `AgentProgressStepper.tsx` on Tab 1 while waiting for the Top-3 options.
  * Initializes a `trace_id`, collects structured `agent_steps[]` from every sub-agent, and **persists updated memory** back to `agent_memory` after every agent run, guest message, landlord Re-Analyze note, or landlord option selection.
  * Triggers **reactive re-evaluation** whenever a new `guest_interactions` row arrives mid-case, a landlord submits Re-Analyze context, or **any** linked `field_dispatches` row is marked `blocked`.
  * *(Production Hardening)* Adds optimistic ClickHouse claim locking (`worker_id`) and `±10%` jitter across multiple Cloud Run replicas.

---

### Stage 1 · Intake & Autonomous Self-Service Gate

#### 1. `IntakeTruthCheckAgent` (`agents/crew/intake_agent.py` + `agents/media/gradium_voice.py` + `agents/media/multimodal.py` + `agents/tools/truth_checker.py`)
* **Input:** Real-time **Gradium voice stream** (STT transcript + language), guest **video clip** (`expo-camera` MP4), **pictures** (`expo-image-picker` JPEG/PNG), or **text** (`en`, `de`, `fr`, `it`, `es`) + `reservation_id` / `unit_id`.
* **Responsibilities:**
  * **Gradium Real-Time Voice + Gemini 2.5 Flash Native Visual Analysis:** **Gradium** delivers low-latency multilingual STT/TTS across Guest, Landlord, and Field Worker, while **Gemini 2.5 Flash** natively inspects uploaded video and pictures (reading `F.28` off the Vaillant boiler LCD, assessing mould/leaks/bites)—producing `text_en`, `visual_findings`, `issue_category`, `affected_equipment`, `safety_cues` (`toddler`, `asthma`, `gas_smell`, `midnight_lockout`), and `guest_intent`.
  * **Truth-Checked Autonomous Gate:** Cross-checks `knowledge_base` against live `units_snapshot.equipmentAndAmenities`, `external_signals` (`cleaning_and_repairs`, unread `emails`) before answering—preventing stale advice (e.g., never recommending a replaced `Vodafone Station` when a `FRITZ!Box 5590 Fiber` is installed, or an `out_of_order` washing machine).
* **Handoff:** Passes the draft self-service answer, cited ClickHouse truth records, and extracted safety/equipment cues to **`AutonomyConfidenceJudgeAgent`** for independent scoring.

#### 2. `AutonomyConfidenceJudgeAgent` (`agents/crew/autonomy_judge_agent.py`)
* **Role:** Independent verifier/judge (separation of duties—never lets the intake agent grade its own answer) that computes **`accuracy_score` (`0–100%`)** and **`requires_field_worker` (`true/false`)** before any autonomous reply is sent to the guest.
* **Scoring Rubric (`accuracy_score`):**
  * **Live Truth Alignment (40%):** Draft answer matches live `units_snapshot`, `cleaning_and_repairs`, and unread `emails` with zero stale-KB contradiction.
  * **Safety & Vulnerability Clearance (30%):** Zero safety/health cues (no toddler in cold flat, no gas/water leak, no midnight lockout, no pests/mould).
  * **Zero Physical Action Verification (30%):** Confirmed `requires_field_worker == false` (no repair, delivery, lock battery swap, cleaning, relocation, or refund/owner consent needed).
* **Strict Gate Rule:**
  * **PASS (`accuracy_score > 95%` AND `requires_field_worker == false`):** Approves autonomous reply (`ai_self_service_attempt` → persisted as `self_resolved` in ClickHouse + **Tab 3** once confirmed).
  * **FAIL (`accuracy_score <= 95%` OR `requires_field_worker == true`):** Blocks autonomous close and escalates immediately to Stage 2 (`analyzing_agents` → **Landlord Tab 1**), logging `accuracy_score`, `requires_field_worker`, and blocking reason in `agent_reasoning_traces`.

---

### Stage 2 · Parallel Investigation (`ParallelAgent`)

#### 3. `ContextPolicyAgent` (`agents/crew/context_policy_agent.py` + `agents/tools/calendar_matcher.py`)
Combines cross-stay memory, SOP/ownership rules, and relocation inventory into one focused specialist backed by deterministic ClickHouse tools:
* **Cross-Stay & Email Memory:** Pulls `guest_interactions` (before/during/after), `reservations_snapshot`, `units_snapshot` (including **`building_part`** such as `Vorderhaus` vs. `Hinterhaus` and **`owner_budget_limit_eur`**), `smart_locks`, unread ops `emails`, and prior unit stays (e.g., *"itchy bed sheets"* 9 days before bed bugs, or Nov 12 `F.28` repair `jobId 31360996` + 4,380 EUR quote).
* **SOP, Ownership & SLA Rules (`HOW_WE_WORK.md`):** Classifies `root_cause_type` (`unit` vs. building `Hausverwaltung` vs. `calendar`), sets `sla_tier` (`Urgent`, `High ≤ 2h`, `Medium`, `Low ≤ 24h`), evaluates `requires_owner_consent` against `owner_budget_limit_eur`, and applies compensation policy (*fix first, compensate second*).
* **Relocation Inventory Tool:** Queries `units_snapshot` + `reservations_snapshot` for available replacement units in strict SOP priority order (same building & type → same building equal/better → nearby same category → anywhere in city / hotel bridge) respecting guest capacity, toddler/crib, and pet rules.

#### 4. `ResourceReasoningAssignAgent` (`agents/crew/resource_agent.py` + `agents/tools/clickhouse_tools.py` + `agents/tools/tavily_search.py`)
* **Role:** Reasons over the **exact guest issue, building/owner constraints, and live ClickHouse workforce data** to select—and justify—the best person(s) and external partners to fix the problem. When **no internal or contracted partner is available**, automatically searches the web via **`tavily-python`** to find, evaluate, and rank qualified local specialists.
* **Three-Step Grounded Reasoning (ClickHouse → Tavily Fallback → LLM):**
  1. **Grounded ClickHouse Lookup (`< 10 ms` tool call):** Queries `people_snapshot` (seeded from `people.json`) joined with active `field_dispatches` for the target city at `SIMULATED_NOW`, retrieving real `shift_availability`, open job counts, `experience_tags[]`, and `languages[]`:
     $$\text{BaseScore} = 0.35 \cdot \text{city\_match} + 0.30 \cdot \text{shift\_available} + 0.20 \cdot \text{experience\_match} + 0.15 \cdot \text{language\_match}$$
  2. **External Specialist Fallback (`tavily-python`, triggered only when no available ClickHouse match exists):**
     * If ClickHouse returns zero available/qualified candidates (e.g., all contracted technicians are off-shift/booked, or a niche trade is missing from `people_snapshot`), calls `TavilyClient.search()` with a localized query (e.g., `"24h Notdienst Gastherme Vaillant F.28 Berlin 10437"`).
     * Extracts structured vendor candidates (company/specialist name, specialty/expertise, phone/URL, 24h/weekend availability, district proximity) and logs the search query + source URLs in `agent_reasoning_traces.evidence_refs[]`.
  3. **Contextual Assignment Reasoning (LLM step):** Evaluates the ClickHouse pool (or Tavily-discovered specialists) against the specific guest issue:
     * **Technical & SOP fit:** Boiler `F.28` → `Haustechnik Kowalczyk`; electrical → `ElektroBlitz Berlin`; pests → `Schädlingsfrei Wien` + PM (`Katharina Gruber` / `Stefan Huber`) for owner `Herbert Lechner`'s entry rule (`kne-5a470477d5d1`).
     * **Weekend/shift & live workload:** On Saturday `2026-11-28`, rules out `Jonas Albrecht` (*Mon–Fri*) in favor of on-call `Sophie Wendt` (*Sat 28.11 & Sun 29.11, car + spare keys*); checks active `in_apartment` jobs to avoid overload.
     * **External vendor vetting (when Tavily is used):** Ranks discovered external specialists by **trade/equipment match**, **24h/weekend availability**, **proximity to the unit**, and **source credibility**, tagging them with `source: "external_web_tavily"` and `requires_owner_consent: true` (non-contracted vendor).
     * **Time-of-day & language fit:** Routes `23:00–07:00` lockouts to `Marek Nowak` and matches guest/worker languages (`de`, `en`, `pl`, `hr`, `it`, `fr`, `es`, `tr`).
* **Output:** Populates `assigned_people[]` as structured objects (`{person_id, name, role, source, expertise, due_at, contact_ref, assignment_reason}`)—where `source` is `"internal"`, `"partner"`, or `"external_web_tavily"`, `expertise` comes from `people_snapshot.experience_tags[]` or Tavily snippets (nullable if absent), and `due_at` is derived from the SLA/arrival deadline—plus an assignment rationale in `agent_reasoning_traces.agent_steps[]`.

---

### Stage 3 · Proposal Synthesis, Evaluation & Top-3 Ranking

#### 5. `ProposalRankerAgent` (`agents/crew/proposal_ranker_agent.py`)
Combines solution generation and multi-criteria evaluation into **one structured Pydantic `response_schema` call** (`google-genai`) to keep latency low while maintaining full decision auditability:
* **Candidate Generation & Hard Feasibility Filters:** Considers operational levers including: Immediate Containment/Emergency Dispatch (internal/partner or Tavily external specialist), Proactive Relocation/Hotel Bridge, Scheduled Standard Fix + Refund, Building/Owner Escalation, Autonomous Pre-emptive Action, and—when critical facts are still missing—an **"Ask Guest / Request Additional Information"** option (`action_type: "request_info"` with a pre-drafted question for the Guest ↔ Landlord chat). Filters out invalid paths and records rejected paths in `ruled_out_options[]`.
* **External Specialist Scoring:** When `ResourceReasoningAssignAgent` supplies Tavily-discovered external specialists (`source: "external_web_tavily"`), `ProposalRankerAgent` explicitly evaluates and ranks them against the same 5-criterion rubric (accounting for non-contracted call-out cost, owner-consent requirement, and verification risk) alongside relocation or scheduled-partner options so the landlord gets a fair side-by-side Top-3 comparison.
* **Ranking Rule (Strict High-to-Low) & Multi-Criteria Scoring Algorithm:**
  All feasible candidates are scored on a `0–100` scale and **strictly ordered from highest score to lowest** (`rank = 1` highest → `rank = 3` lowest among Top 3), using a deterministic 4-step algorithm:
  1. **Hard Feasibility Filter:** Disqualify any candidate violating a hard constraint (wrong `building_part`, already-failed self-reset, unavailable staff/unit, pet/capacity violation) and log it in `ruled_out_options[]`.
  2. **Dynamic Weight Vector ($w$):** Start with the base rubric weights below; if `safety_cues` are present (`toddler`, `asthma`, `gas_smell`, `midnight_lockout`), shift weight from Cost to Safety ($w_{\text{safety}} = 0.45$, $w_{\text{cost}} = 0.05$) so a cheap unsafe option never outranks a safe one.
  3. **Composite Score Formula (clamped to `[0, 100]`):**
     $$\text{FinalScore}(o) = \operatorname{clamp}_{[0,100]}\!\left(\sum_{k=1}^{5} w_k \cdot s_k(o) - P_{\text{external}}(o) + B_{\text{memory}}(o)\right)$$
     * $s_k(o) \in [0, 100]$: sub-score for each criterion in the rubric below.
     * $P_{\text{external}}(o) = 5$ if `o` relies on a non-contracted **Tavily** vendor (`source == "external_web_tavily"`), else `0` (so contracted partners win ties, while Tavily still ranks #1 when no partner is available).
     * $B_{\text{memory}}(o) \in [-5, +5]$: bounded **Landlord Memory Adjustment** from `agent_memory` (`+3` for strategies previously favored by this landlord; `-5` for strategies rejected in a prior Re-Analyze round).
  4. **High-to-Low Sort, Deterministic Tie-Break & Diversity Guard:**
     ```python
     # Sort strictly high-to-low with deterministic safety-first tie-breaker
     ranked = sorted(
         feasible_options,
         key=lambda o: (o.final_score, o.safety, o.speed, o.policy, -o.estimated_cost_eur),
         reverse=True,
     )
     # Pick Top 3 with distinct strategy_type (e.g., repair, relocation, refund/info)
     top_3 = select_top_k_diverse(ranked, k=3)
     for idx, opt in enumerate(top_3, start=1):
         opt.rank = idx  # rank 1 = highest score, rank 2 = 2nd, rank 3 = 3rd
     ```

| Criterion | Base Weight | Safety-Cue Weight | What It Measures |
|---|---|---|---|
| **Safety & Guest Wellbeing** | **35%** | **45%** | Protects vulnerable guests (toddlers, asthma, midnight lockouts, mould/pests) |
| **Speed to Containment / SLA** | **25%** | **25%** | Time until guest is warm, inside, connected, or relocated relative to SLA |
| **Policy & Consent Compliance** | **15%** | **15%** | Adheres to `HOW_WE_WORK.md`, `owner_budget_limit_eur`, and `Hausverwaltung` boundaries |
| **Cost Efficiency** | **15%** | **5%** | Balances weekend/emergency call-out surcharges vs. weekday rates and refund exposure |
| **Review & Churn Risk Mitigation** | **10%** | **10%** | Likelihood of preventing cancellation, chargeback, or 1–2★ review before deadline |

* **Output:** Writes the **Top 3 ranked solutions** to `case_solutions` (`rank 1..3`, `score_breakdown`, `assigned_people[]` with `expertise` & `due_at`, cost, ETA, drafts) and writes `thinking_summary`, `agent_steps[]`, `evidence_refs[]`, and `ruled_out_options[]` to `agent_reasoning_traces`.

---

### Background Proactive Scanner

#### 6. `BorderCaseWatcherAgent` (`agents/crew/border_watcher.py` — Pure Python/SQL 15s Loop)
* **Role:** Runs deterministic ClickHouse SQL scans every 15 seconds (zero LLM cost while idle) relative to `SIMULATED_NOW` to catch silent risks:
  * `smart_locks.batteryLevel <= 15%` + same-day/night arrival (`Lindenhof 11` at `9%`, `23:30` arrival)
  * Double bookings (`paid` overlapping reservations in `Kanalblick Work and Stay`)
  * Unlinked unread ops emails (building heating outage, door-code rotation `8124#`)
  * Cross-stay chronic unit keywords (`itchy sheets` → bed bugs)
  * Expiring review-window compensation promises (`Owen Garrity`)
  * Delayed cleaner turnovers vs. early check-ins (`Emma Berger`)
* **Routing:** Only invokes `OrchestratorAgent` when a signal fires (skipping Stage 1A multimodal voice/video/photo/text NLU, **but still passing through Stage 1B `AutonomyConfidenceJudgeAgent`**). Purely informational verified updates with `accuracy_score > 95%` and `requires_field_worker == false` (e.g., pushing verified door-code rotation `8124#` to `Carlos Medina`) can auto-resolve and persist to **Tab 3**; anything requiring a field worker, relocation, or `accuracy_score <= 95%` (e.g., battery swap, double booking, bed-bug calendar block) routes to Stage 2 → **Tab 1**.

---

## 3. Worked Evaluation Example (`F.28` Boiler Failure · `Lindenhof Loft 31`, `SIMULATED_NOW = 2026-11-28T09:15:00+01:00`)

**Context:** Anna Zielińska reports `F.28` boiler failure (15 °C, 2-year-old son). `ContextPolicyAgent` links Nov 12 `jobId 31360996` + 4,380 EUR quote, verifies `building_part = 'Hinterhaus'` (ruling out unread `Vorderhaus` pump email `9acba215`), and marks `Urgent` + `requires_owner_consent=true`. `ResourceReasoningAssignAgent` rules out `Jonas Albrecht` (Mon–Fri) and assigns on-call `Sophie Wendt` (car + spare keys) + `Haustechnik Kowalczyk` (gas boiler specialist, 180 EUR weekend call-out) + `Felix Brandt` (Sat Central Ops, for Option 2).

| Candidate Option | Safety (35%) | Speed (25%) | Policy (15%) | Cost (15%) | Review Risk (10%) | Total Score | Rank / Outcome |
|---|---|---|---|---|---|---|---|
| **Weekend emergency repair + 2nd electric heater** | 90 | 95 | 85 | 70 | 85 | **87.0** | **Rank 1 (Recommended)** |
| **Proactive move to warm equal/better unit + Monday repair** | 98 | 88 | 80 | 55 | 95 | **86.1** | **Rank 2** |
| **Deliver 2nd heater today + Monday 08:00 tech + 30% refund** | 65 | 70 | 90 | 85 | 50 | **71.5** | **Rank 3** |
| *Autonomous boiler reset guide via chat* | — | — | — | — | — | *Ruled Out* | Guest already confirmed reset failed |

---

## 4. Reactive Mid-Case Re-Evaluation Workflow

Cases are **not static** after the landlord picks an option on Tab 1:
1. **Landlord Additional Context Loop (`POST /cases/{id}/reanalyze`):** Before approving an option on Tab 1, the landlord can type extra context, constraints, or instructions into the feedback textarea and submit it to the agents. FastAPI logs the note and sets `cases.status = 'analyzing_agents'`, prompting `OrchestratorAgent` to re-run Stage 2 + Stage 3 with the new input and produce a fresh Top-3 set—iterating until the landlord selects a solution or assigns someone.
2. **New Guest or Landlord Chat Message (`guest_interactions`):** If back-and-forth Guest ↔ Landlord chat reveals new facts (e.g., guest answers a clarification question or reports worsening conditions), `OrchestratorAgent` can re-run Stage 2 + Stage 3 with the updated thread and refresh **Tab 1**.
3. **Multi-Dispatch Blocker (`any` `field_dispatches.status = 'blocked'` + Field Chat Context):** When **any** assigned worker taps `blocked` in the **Field Worker Mobile App** (or reports in `dispatch_messages` that the problem cannot be solved on site, e.g., *"gas valve unavailable until Monday"*), FastAPI transitions the parent `case` back to `analyzing_agents`, triggering `OrchestratorAgent` (reading the latest `dispatch_messages`) to generate fresh Top-3 recovery options for **Tab 1**.
4. **External Signal Arrival (`external_signals`):** If a new `Hausverwaltung` email or overlapping Expedia booking arrives mid-case, `BorderCaseWatcherAgent` attaches it to the active `case_id` and triggers re-evaluation.

---

## 5. Persistent Agent Memory Architecture (`agent_memory` + `memory_store.py`)

To keep full continuity across multi-turn Guest ↔ Landlord conversations, iterative Re-Analyze rounds, and future stays, the crew uses a **two-tier ClickHouse-backed Memory Layer** loaded into `google-adk` session state on every invocation:

| Memory Tier | Scope (`memory_scope`) | What Is Stored & Tracked | How Agents Use It |
|---|---|---|---|
| **Short-Term Working Memory** | `case` (`case_id`) | Rolling summary of all **guest messages** (voice/video/photo/text), **landlord chat replies**, **landlord Re-Analyze constraints** (e.g., *"cap repair at 150 EUR"*), **options previously proposed/rejected**, **option chosen by the landlord**, and **field worker `dispatch_messages`**. | Prevents `ProposalRankerAgent` from repeating rejected options or forgetting landlord constraints across Re-Analyze iterations and mid-case blockers. |
| **Long-Term Landlord Memory** | `landlord` (`owner_id` / `landlord_id`) | History of **options chosen and people overrides** made by this landlord (e.g., *"prefers relocating families with toddlers over partial refunds"*, *"prefers Sophie Wendt on Berlin weekends"*). | Biases `ProposalRankerAgent` and `ResourceReasoningAssignAgent` toward the landlord's proven preferences while still explaining trade-offs. |
| **Long-Term Unit Memory** | `unit` (`unit_id`) | Chronic equipment issues, past repair outcomes, building-part rules (`Vorderhaus` vs. `Hinterhaus`), and follow-ups (e.g., 2009 Vaillant boiler in Loft 31). | Gives `ContextPolicyAgent` instant cross-stay recall without re-scanning raw logs from scratch. |
| **Long-Term Guest Memory** | `guest` (`guest_email` / `guest_id`) | `preferredLanguage`, communication style, past stays, and any open/unkept compensation promises (e.g., `Owen Garrity`). | Ensures `IntakeTruthCheckAgent` and `ProposalRankerAgent` personalize tone and flag repeat-guest sensitivities. |

* **Writeback Triggers:** `memory_store.py` updates `agent_memory` (`ReplacingMergeTree(updated_at)`) automatically on: (1) every new `guest_interactions` message, (2) every Landlord **Re-Analyze** submission, (3) every Landlord **option selection / people override**, (4) every Field Worker **blocker or resolution**, and (5) final case **closure**.


---

## 6. Implemented Production Upgrades (`gemini-3.8-flash`, Event-Driven Trigger, GCS Vision & Same-Building Merge)

1. **Event-Driven Execution (`POST /trigger`, Zero Idle Polling):** `agents/main.py` runs an asyncio HTTP server (`/health` + `POST /trigger`) woken strictly by `backend/services/agent_trigger.py` when a conversation state changes (`intake`, `analyzing_agents`, `reanalyze`, guest escalation, or SLA Chaser escalation). Duplicate queries are skipped via `_processed_fingerprints`.
2. **Live Gemini `3.8-flash` Structured Reasoning:** `agents/tools/gemini_client.py` powers `IntakeTruthCheckAgent`, `ResourceReasoningAssignAgent`, and `ProposalRankerAgent` with `response_mime_type="application/json"`, while keeping deterministic safety guardrails and offline unit-test fallbacks (`PYTEST_CURRENT_TEST`).
3. **Multimodal GCS Media Analysis (`gs://bucket_leito`):** `agents/media/multimodal.py` downloads guest photos, videos, and audio from `gs://bucket_leito/intake/...` into `types.Part.from_bytes(...)` and extracts `visual_findings` surfaced in a highlighted **📷 Image / Media Analysis** callout inside **"How the Agents Thought"**.
4. **Smart Clarification Loop (`awaiting_guest_input`):** When a non-emergency guest report lacks diagnostic details (e.g., *"Hi, I have a problem with the heater"*), `IntakeTruthCheckAgent` automatically sends a tailored clarifying question in the guest's language and tags the ticket `awaiting_guest_input` (ranking `request_info` #1).
5. **Same-Building Automatic Dispatch Merging:** `find_same_building_merge_candidate()` in `agents/tools/clickhouse_tools.py` checks if an already-assigned field worker is scheduled to visit the **same building (`property_id`)** **after (`>`)** the new guest request's timestamp with matching expertise — if so, `OrchestratorAgent` merges both requests onto that worker's visit automatically.
6. **Recurring Unit Fault Detection:** `ContextPolicyAgent` aggregates `cleaning_repair` signals and unit memory to flag repeat-fault apartments (`is_recurring_unit`) for root-cause proposals.
7. **Deterministic Border-Case Watcher:** `agents/crew/border_watcher.py` uses deterministic `case_id`s (`cas-batt-<signal_id>`, `cas-mail-<signal_id>`), checks existence before insert, and marks `external_signals.processed = 1` so proactive alerts never duplicate.
