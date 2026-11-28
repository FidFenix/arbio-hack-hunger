# Arbio · From Guest Problem to Fixed — POC Processes & Web Application Workflow

> **Purpose of This Project**  
> *Fix the guest's problem without a person if you can. When you cannot, take the grunt work off the person who steps in, and chase the fix through the teams until it is actually done.*
>
> The three layers from the track text are a suggestion, not a rule:
> 1. **Solve the guest problem without a person** (chat or voice).
> 2. **Help the person who takes over** (listen, suggest, look things up).
> 3. **Manage everything behind the problem** (tickets that know who still has to do what, and change when something new happens).
>
> Pick one, combine them, or solve the problem from a different angle. There is no expected output, and you do not have to use every file or every situation.

---

## 1. Executive POC Overview

Today at Arbio, when an apartment guest runs into an issue (broken heating on a cold Saturday, a locked door at midnight, mould in the bathroom, a Wi-Fi outage before a client call, or a double-booked flat), resolution breaks down across fragmented tools:
* Guest messages arrive in 5+ languages across Airbnb, Booking.com, Expedia, WhatsApp, email, and phone.
* Critical context lives outside the core booking system—in unread ops emails (building management notices, monthly door code changes, repair quotes), stale knowledge-base pages, maintenance notes, and prior guests' conversations.
* There is no unified ticket ("case") model linking guest complaints, candidate decisions, owner consent, team dispatch, and fix confirmation.

This **Proof of Concept (POC)** unifies all three track layers into a **three-sided, ClickHouse-backed Web Application** powered by a **background multi-agent pipeline**:

1. **Guest Voice & Text Web App (Layer 1 — Intake & Self-Service):** The guest can speak their problem by voice *or* type it via text chat in their native language (with automatic text fallback if microphone access, network bandwidth, or Speech-to-Text fails). Simple, verified issues are resolved autonomously on the spot; complex or physical issues are captured with full context and escalated without forcing the guest to repeat themselves.
2. **Background Multi-Agent Reasoning Engine (Layer 2 — Context, Auto-Assignment & Top-3 Synthesis):** Specialized agents cross-reference the live voice transcript or text message against reservation data, unit equipment status, smart-lock telemetry, ops emails, team availability/experience in `people_snapshot`, and historical stay threads—then generate and persist the **best 3 actionable solutions** (with pre-assigned people and reasoning traces) to ClickHouse.
3. **Supervisor / Landlord Four-Tab Decision Dashboard (Layers 2 & 3 — Human-in-the-Loop & Oversight):** A separate real-time web dashboard with **four tabs**:
   * **Tab 1 — Live Issues & Agent Proposals:** Incoming issues in real time, live guest conversation updates (before, during, and after the issue), agent reasoning traces, and the **3 AI-generated solution cards** with automatically pre-assigned people.
   * **Tab 2 — Active Decisions & Field Updates:** Current decisions **already made** by the supervisor/landlord that are actively being executed—showing the approved option, dispatched people, and live status/notes from the field workers fixing the issue (`assigned → en_route → in_apartment → fixed / blocked`).
   * **Tab 3 — Auto-Resolved by Agents:** Issues solved autonomously without landlord approval, the agents' reasoning summary, and live execution status of any pre-emptive team dispatch.
   * **Tab 4 — History & Audit:** Closed-case archive, immutable decision audit timeline, and knowledge-sync log.
4. **Field Worker Portal (Layer 3 — Execution & Status Tracking):** A dedicated mobile-friendly web frontend for cleaners, technicians, and property managers to view their assigned jobs and update issue status (`assigned → en_route → in_apartment → fixed / blocked`) in real time.

---

## 2. End-to-End Web Application Process Flow

```mermaid
flowchart LR
    G["Guest Voice & Text Web UI<br/>(Mic STT/TTS + Text Chat Fallback)"] -->|"1. Voice or text problem + booking context"| T["Agent 1: Intake & Self-Service Router"]
    T -->|"Verified FAQ / Safe self-fix"| R1["Autonomous Voice / Chat Resolution<br/>+ Log in Tab 3 (Auto-Resolved)"]
    T -->|"Needs physical action, move,<br/>approval, or compensation"| Crew["Background Multi-Agent Crew<br/>(Context, SOP, Resource Auto-Assign, Synthesizer)"]
    DB[("ClickHouse Warehouse<br/>Cases, Top-3 Solutions, people_snapshot,<br/>Reasoning Traces, Dispatches, Audit Log")]
    Crew -->|"2. Persist Incident +<br/>Best 3 Solutions + Pre-Assigned People"| DB
    DB -->|"3. Real-time feed (3s poll)"| Dash["Supervisor / Landlord Dashboard (4 Tabs)<br/>Tab 1: Live Issues + Top-3 + Guest Feed<br/>Tab 2: Active Decisions + Field Updates<br/>Tab 3: Auto-Resolved + Team Status<br/>Tab 4: History & Audit"]
    Dash -->|"4. Landlord chooses 1 option<br/>(+ digital consent if over budget)"| Dispatch["Automated Team & Field Dispatch<br/>(Prop Mgmt, Cleaners, Techs, Central Ops)"]
    Dispatch -->|"5. Field Worker Portal (5s poll)<br/>Status updates + resolution record"| DB
    DB -->|"6. Verify fix & notify guest<br/>(Voice / Text / Channel + KB Sync)"| Close["Case Verified & Closed (Tab 4)"]
```

---

## 3. Detailed Core Processes

### Process 1 · Guest Voice & Text Intake & Autonomous Triage (Guest Web Portal)

**Actor:** Guest (in-house, arriving, pre-arrival, or post-checkout)  
**Interface:** Guest Voice & Text Web App (browser microphone + always-available text input box + photo upload + reservation verification)

1. **Session & Context Binding**
   * The guest opens the web app (via booking link, QR code in the apartment, or check-in guide) and authenticates with booking reference/unit or reservation ID.
   * The app loads the guest's `preferredLanguage` (`en`, `de`, `fr`, `it`, `es`), active `reservation`, `unit` profile, and `smart_locks` state.
2. **Multimodal Input: Voice Capture with Seamless Text Fallback**
   * **Voice Mode (Primary):** The guest speaks their issue naturally by voice (e.g., *"Hello, there is no heating and no hot water since the night, the boiler shows F.28 and our two-year-old son is cold"* or Italian/German/French requests). Speech-to-Text (STT) streams the transcript in real time so the guest can see and edit any misheard words.
   * **Text Mode (Fallback & Co-Input):** A text chat box (with optional photo attachment for issues like mould or bites) is always available alongside the microphone. If microphone permissions are denied, audio quality is poor, STT confidence is low, the guest's phone battery/connection is weak (e.g., late-night `8%` battery in `S02`), or the guest simply prefers typing, the UI seamlessly falls back to text input without losing session state.
   * **Unified Extraction:** Both voice transcripts and text messages flow into the same NLU extractor to identify **issue category**, **severity/safety cues** (child/asthma/locked out/gas/water leak), **affected equipment**, and **guest intent** (fix, move, refund, late checkout, extra item).
3. **Truth-Checked Autonomous Resolution Gate ("Fix without a person if you can")**
   * Before answering, the agent **validates knowledge entries against live system truth** (preventing stale auto-replies found in the data—e.g., never instructing a guest to restart a `Vodafone Station` when `cleaning_and_repairs` shows it was replaced by a `FRITZ!Box 5590 Fiber`, and never claiming a washing machine is available when `equipmentAndAmenities` marks it `out_of_order`).
   * **If safely self-resolvable** (e.g., verified Wi-Fi password, Sunday shop rules, luggage storage, non-faulty check-in instructions, valid door code):
     * The agent replies in the guest's chosen modality—via **Text-to-Speech (TTS) + on-screen text card** in voice mode, or **text chat reply** in text mode.
     * The guest confirms (by voice or quick-reply button/text) whether the fix worked.
     * If confirmed, the system records a **self-resolved case** in the database (zero human workload).
   * **If physical intervention, policy exception, move, refund, or uncertainty is detected** (or if the guest reports a failed self-reset):
     * The agent acknowledges empathy, provides any immediate safe containment tips (e.g., location of the electric heater in the hallway cupboard, safety check *"Is anyone in danger?"* for building emergencies), sets an honest response expectation (respecting `07:00–23:00` vs. night-phone rules), and triggers **Process 2** in the background.

---

### Process 2 · Background Multi-Agent Reasoning & Top-3 Solution Synthesis

**Actor:** Background Agent Crew (asynchronous, event-driven)  
**Trigger:** Escalated voice/text incident, unread guest message, or proactive border-case alert

Instead of dumping raw chat logs onto an operator, a coordinated group of agents investigates all data sources in parallel and produces the **best 3 distinct, executable solutions**:

1. **Context & Cross-Stay Memory Agent**
   * Pulls the full guest thread (`conversations.json`), unit equipment (`units.json`), smart-lock status & battery (`smart_locks.json`), and **unlinked ops emails** (`emails.json`) matched by address, building, or owner name.
   * Scans **chronological unit history** for recurring or precursor signals (e.g., prior guest reporting *"itchy bed sheets / red spots"* 9 days before a bed-bug complaint in `Stadtbahn Studio`, or prior `F.28` boiler failure in `Lindenhof Loft 31`, or October mould treatment in `Lindenhof Garden Flat 02`).
2. **SOP, Ownership & Policy Agent**
   * Applies operational rules from `HOW_WE_WORK.md`:
     * **Who owns the fault?** Unit equipment (`unit` / `owner` / `Property Management`) vs. common building system (`Hausverwaltung` / building management, e.g., central heating pump in Lindenhof front building or Hofgarten Top 12 noise warnings).
     * **SLA & Urgency:** `Urgent` (at once), `High` (≤ 2h), `Medium` (same working day), `Low` (≤ 24h).
     * **Approval & Budget Gates:** Repairs above budget or physical flat changes require **written owner consent**; compensation follows *fix first, compensate second* and policy limits (`Guest Comm` vs. `Guest Experience` vs. senior/Finance).
     * **Relocation Rules:** Checks replacement flats in priority order (same building & type → same building equal/better → nearby same category → anywhere in city) with capacity/pet constraints and *holds* the unit before offering.
3. **Resource Reasoning & People Auto-Assignment Agent**
   * **Grounded ClickHouse Lookup (`< 10 ms`):** Queries `people_snapshot` (seeded from `people.json`) joined with active `field_dispatches` to score candidates by `(city_match, shift_availability, experience_match, language_match)` and live workload.
   * **Contextual Assignment Reasoning:** Reasons over the ranked pool against the specific guest issue, time of day (e.g., `Marek Nowak` for night-phone lockouts), owner-entry rules (e.g., `Herbert Lechner` requires PM entry), and specialist fit (`Haustechnik Kowalczyk`, `ElektroBlitz Berlin`, `Installateur Wagner`, `Schädlingsfrei Wien`, `CleanCrew Berlin`, `Sauber & Co Wien`, `Lena`, `Tomás`, `Aylin`, `Jonas`, `Sophie`, `Katharina`, `Stefan`).
   * Writes the **selected `assigned_people[]` and assignment rationale** into `case_solutions` and `agent_reasoning_traces`, which the Supervisor/Landlord sees pre-filled on each solution card in Tab 1 (with an override dropdown before approving).
4. **Solution Synthesizer Agent (Top-3 Ranking, Reasoning Trace & DB Write)**
   * Synthesizes **3 structured, ranked solutions** (typically spanning: **Option 1 — Fast Containment / Immediate Repair**, **Option 2 — Relocation / Alternative Fulfillment**, **Option 3 — Scheduled Standard Fix + Partial Refund / Escalation**).
   * Each option includes:
     * Clear title & rationale
     * Target **teams & specific people** to dispatch
     * Estimated **cost** (e.g., weekend surcharge vs. weekday rate) and **ETA**
     * **Owner consent required?** (`true/false`) & **Calendar impact** (e.g., block unit, move cleaning job)
     * Pre-drafted **guest communication** in the guest's language + **owner/partner message** if needed
   * **Generates an "Agent Thinking Summary" (Reasoning Trace)** for the Supervisor/Landlord:
     * **Per-Agent Findings Summary:** Concise bullet trail of what Context, SOP/Policy, and Resource agents observed (e.g., *"Context Agent linked unread email `9acba215` + prior Nov 11 `F.28` job; Policy Agent confirmed unit-level boiler repair > budget threshold requires owner consent; Resource Agent verified `Haustechnik Kowalczyk` speaks `de/pl` and `Jonas Albrecht` is on Berlin PM duty"*).
     * **Evidence Citations:** Exact record IDs (`reservation_id`, `email_id`, `job_id`, `smart_lock_id`, stale `knowledge_id`) supporting the diagnosis.
     * **Ranking & Ruled-Out Alternatives:** Explains why Option 1 ranks above Options 2 and 3, and why certain paths were discarded (e.g., *"Autonomous reset skipped: guest already confirmed reset failed twice"*).
   * Writes the **Case record**, **Context Brief**, **Agent Reasoning Trace**, and **3 Candidate Solutions** into the **Database**.

#### Example of AI-Generated Top-3 Solutions in the Database (Boiler `F.28` — `Lindenhof Loft 31`)
| Option | Strategy | Teams & People Involved | Cost & Consent | Trade-off |
|---|---|---|---|---|
| **Option 1 (Recommended)** | Emergency technician dispatch today + temporary heating bridge / hotel backup if unfixable | `Property Management DE` (`Jonas Albrecht`), `Haustechnik Kowalczyk`, `Guest Comm` | ~180 EUR call-out + hours; check owner budget limit (`Lindenhof Grundbesitz GmbH`) | Fastest attempt to restore heat for family with 2-year-old; risks part delay until Monday |
| **Option 2** | Proactive move to available equal/better unit (or hotel night if full) + schedule Monday repair | `Central Ops` (`Priya Menon`), `Guest Experience` (`Felix Brandt`), `CleanCrew Berlin` | Relocation / hotel cost + Monday normal-rate tech | Guarantees warm sleep tonight; avoids cold-stay escalation and 2-star review risk |
| **Option 3** | Deliver 2nd electric heater immediately + Monday 08:00 technician + proactive partial refund | `Property Management DE` (`Sophie Wendt`), `Haustechnik Kowalczyk`, `Guest Experience` | Low repair cost + ~25–40% stay refund | Lower immediate outlay, but high discomfort & cancellation risk for toddler family |

---

### Process 3 · Supervisor / Landlord Decision Dashboard (Four Tabs)

**Actor:** Supervisor (Operations Lead / Property Manager) and/or Apartment Landlord (Owner)  
**Interface:** Real-Time Ops & Landlord Web Dashboard — Streamlit app with **four clearly separated tabs**, each with flicker-free `@st.fragment(run_every=...)` partial polling so the landlord's typed notes and scroll position are never interrupted.

---

#### Tab 1 — "Live Issues & Agent Proposals" (Landlord Decision Required)

This tab is the **main command centre** for cases that require a human decision before anyone is dispatched.

1. **Real-Time Incoming Issue Queue (polls every 3 s)**
   * Displays only cases in status `awaiting_landlord_decision`, sorted by composite urgency score (safety/health cues first, then active in-stay, tonight arrivals, review deadline, double booking).
   * Smooth automated stays and already-approved cases are hidden from this queue.
   * Each row shows: unit, guest name, language flag, issue summary, severity badge, and time since intake.

2. **Case Detail Panel — Context, Guest Feed & AI Proposals (opens on row click)**

   **a. Guest Update Feed (live, polls every 3 s)**
   * A chronological message stream showing **all guest interactions linked to this `case_id`**: messages sent *before* the issue was logged (pre-intake), *during* the ongoing conversation with the agent, and any *new messages arriving after* the case was created (e.g., the guest reports heating is still cold after a first attempt, or notifies that they are now also smelling gas).
   * The feed is not a static transcript — it updates in real time via `@st.fragment(run_every="3s")` polling `guest_interactions WHERE case_id = ?`. New arrivals trigger a non-intrusive toast ("New guest message — context updated") without resetting the landlord's current view.
   * Each entry shows: timestamp, input mode (`voice` / `text` / `voice_fallback_text`), native language, auto-translated English summary, and any photo attachments.

   **b. Root-Cause Context Card**
   * Linked unit, reservation dates, payment state, smart-lock battery/state, recent maintenance history, and matched unread ops emails (e.g., *"Hausverwaltung notice: central heating pump work today 08:00–16:00"*).

   **c. "How the Agents Thought" — Reasoning Trace Summary Panel**
   * Transparent, human-readable trace of the multi-agent reasoning pulled from `agent_reasoning_traces`:
     * **Per-agent finding bullets:** what the Context & Memory Agent, SOP & Policy Agent, and Resource Availability Agent each observed (e.g., *"Context Agent linked unread email `9acba215` + prior Nov 11 F.28 job; Policy Agent confirmed unit-level boiler repair > budget threshold requires owner consent; Resource Agent verified `Haustechnik Kowalczyk` speaks de/pl and `Jonas Albrecht` is on Berlin PM duty"*).
     * **Evidence citations:** clickable record IDs (`reservation_id`, `email_id`, `job_id`, `smart_lock_id`, stale `knowledge_id`) linking to source records.
     * **Ranking rationale:** why Option 1 is recommended over Options 2 and 3, and which paths were ruled out (e.g., *"Autonomous reset skipped: guest confirmed reset failed twice"*).

   **d. Three AI-Generated Solution Cards (side by side)**
   * Each card shows: title, strategy rationale, estimated cost & ETA, policy compliance badge, and pros/cons.
   * **Automatically pre-assigned people are shown on each suggested action card** — the Resource Reasoning Agent has already queried `people_snapshot` and reasoned over skills, workload, and constraints to write `case_solutions.assigned_people[]` (`{person_id, name, role, expertise, due_at}`). Each card clearly displays **who will be dispatched**, their **expertise** (when available in `people_snapshot`, e.g., *Heating & Boiler Specialist*), and their **due time** (e.g., *Due today 21:30* or *Before 23:30 arrival*)—no manual lookup is needed.
   * The landlord may **override** the pre-suggested people (e.g., swap a technician) using a dropdown populated from the same `people_snapshot` query before approving.

3. **One-Click Approval, Digital Consent & Immutable Decision Audit Trail**
   * The landlord clicks **"Approve & Dispatch Option X"** (optionally adding a decision note or editing compensation).
   * If the option requires **owner consent** (above budget, physical flat changes), a one-click digital consent confirmation is surfaced inline before dispatch fires.
   * The approval writes an immutable `case_events_log` entry capturing: `actor_id`, `actor_type` (`supervisor`/`landlord`), `selected_option_id`, `trace_id` of the AI reasoning snapshot reviewed, any manual people overrides, decision note, and timestamp — providing full end-to-end traceability.
   * Approval immediately transitions the case to `dispatched` (moving it from **Tab 1** into **Tab 2**) and triggers **Process 4** (automated team dispatch).

---

#### Tab 2 — "Active Decisions & Field Updates" (Decisions Made & In-Progress Fixes)

This tab tracks **current decisions already made** by the supervisor/landlord where field teams are actively working on the fix.

1. **In-Flight Approved Decisions Queue (polls every 3 s)**
   * Displays all cases in status `dispatched`, `in_progress_field`, or `awaiting_guest_confirmation`, sorted by urgency and time since approval.
   * Each row shows: unit, issue summary, **approved option title**, who approved it & when, assigned team/people, and current field status badge.

2. **Live Updates from the People Fixing the Issue**
   * Clicking a case shows the real-time execution feed from `field_dispatches` (updated via the **Field Worker Portal**):
     * **Live Status Pipeline:** `assigned → en_route → in_apartment → fixed` / `parts_ordered` / `blocked`, with exact timestamps for each transition.
     * **Assigned People & Contact:** Exact employees/technicians/cleaners dispatched (`assigned_people[]`) and their ETA.
     * **Field Worker Notes & Resolution Details:** Live notes submitted from the apartment (e.g., *"Boiler pressure valve replaced; testing hot water"* or *"Waiting for part until Monday 08:00"*), parts replaced/ordered, and actual cost (EUR).
     * **Blocker Escalation:** If a field worker marks a job `blocked`, the tab highlights the blocker immediately and the case is also surfaced back in **Tab 1** for a new decision.

3. **Ongoing Guest Updates & Closure Gate**
   * Shows any **new guest messages** arriving after dispatch (e.g., *"The technician just arrived"* or *"Hot water is working again!"*) via the live `guest_interactions` feed.
   * Once the field worker marks the job `fixed` and the guest confirms resolution (Process 5), the case moves out of Tab 2 into **Tab 4 (History & Audit)**.

---

#### Tab 3 — "Auto-Resolved by Agents" (No Landlord Approval Needed)

This tab shows cases where the multi-agent crew resolved the problem **autonomously**, without requiring the landlord to intervene. The landlord uses it for oversight, quality review, and to monitor field team execution when physical actions were dispatched automatically.

1. **Auto-Resolved Case Feed (polls every 5 s)**
   * Cases in status `self_resolved` (pure AI self-service: FAQ answer, door code, Wi-Fi password, stale knowledge corrected) or cases where the agent autonomously dispatched a low-risk pre-emptive action (e.g., battery swap before midnight arrival when `batteryLevel ≤ 15%`).
   * Each row shows: unit, trigger signal, auto-resolution type, timestamp, and outcome sent to guest.

2. **Per-Case: Agent Reasoning Summary ("How It Thought")**
   * Full transparency into the autonomous decision — rendered from `agent_reasoning_traces`:
     * Which data sources the agent cross-referenced.
     * Which SOP/policy rule permitted autonomous action (no owner consent needed, within budget, safe self-service category).
     * The exact response or action taken (e.g., *"Sent updated Wi-Fi password `Lindenhof5590` from units.json via TTS + text"* or *"Pre-emptive battery swap job dispatched to `Sophie Wendt (Property Management DE)` at 10:00 for Lindenhof 11 arrival at 23:30"*).
     * Evidence citations: the knowledge entry checked, the equipment field confirmed, the email matched.

3. **Field Team Execution Status (for autonomous dispatches)**
   * When an auto-resolved case involved a physical dispatch (pre-emptive maintenance, proactive battery swap, door code push), the tab shows the live **field execution status** of the assigned team:
     * Status pipeline: `assigned → en_route → in_apartment → fixed` / `blocked` (with timestamps at each stage).
     * Who is on site, their ETA, and any resolution notes they have submitted.
     * If a field worker marks a job `blocked`, the system automatically re-opens it into `awaiting_landlord_decision` and surfaces it in Tab 1.

---

#### Tab 4 — "History & Audit" (All Closed Cases)

A read-only audit and reporting view for closed cases.

1. **Searchable Case Archive** filtered by unit, date range, issue category, resolution type, and responsible team.
2. **Full Decision Audit Timeline per Case:**
   * Chronological event stream from `case_events_log`: Guest/Signal Trigger → Per-Agent Findings (`trace_id`) → Landlord/Supervisor Selection & Rationale (if applicable) → Dispatched People → Field Resolution → Guest Confirmation.
3. **Who Did What — Responsible People Record:**
   * Exact employee IDs, external companies, and timestamps associated with every job in the resolution chain, pulled from `field_dispatches.resolved_by[]`.
4. **Knowledge Sync Audit:**
   * Shows which `knowledge` entries or `units.equipmentAndAmenities` fields were automatically updated as a result of the resolution (e.g., router model corrected, washing machine marked back `operational`).

---

---

### Process 4 · Automated Team Dispatch, Field Execution & Resolution Recording

**Actor:** Dispatched Field Workers (`Property Management`, `CleanCrew` / `Sauber & Co`, `Technicians`, `Central Ops`, `Guest Experience`)  
**Interface:** **Field Worker Portal** — a dedicated, lightweight Gradio web app (separate from the guest portal and ops dashboard) accessible from any mobile browser. Field workers log in with their `person_id` or team code and see only the jobs assigned to them.

1. **Automated Work Breakdown & Assignment (ClickHouse-Driven)**
   * The backend's `dispatcher.py` service, triggered immediately after the landlord approves an option (or autonomously for pre-emptive dispatches), creates linked **Job/Task records** in `field_dispatches` and routes them to the right team and person.
   * **Assignment is not manual** — the Resource Availability Agent pre-computed the ranked candidate list from `people_snapshot` during Process 2 (filtering by `city`, `department`, `shift_availability`, `languages`, `experience_tags`). The landlord-approved `assigned_people[]` from `case_solutions` are written directly into `field_dispatches.assigned_people[]`.
   * Assignment examples:
     * *Bed bugs in Stadtbahn Studio:* `Property Management AT` (`Katharina Gruber` / `Stefan Huber`) contacts owner `Herbert Lechner`; `Guest Experience` processes hotel/refund for `Chloé Laurent`; `Central Ops` blocks calendar and handles tomorrow's arrival (`Mateusz Wójcik`); `Schädlingsfrei Wien` gets the 2-visit pest treatment job.
     * *Midnight lock battery critical (Lindenhof 11):* `Property Management DE` (`Sophie Wendt`) gets an urgent battery-swap job before `23:30` arrival, or `Marek Nowak` (night phone) receives key-box backup code ready on one click.

2. **Field Worker Portal — Job View & Status Updates (`frontend/field_portal/`)**
   * Each field worker opens the Field Worker Portal (Gradio, polling every 5 s via `gr.Timer`) on their phone/tablet.
   * They see a **personal job list** filtered by their `person_id` from `field_dispatches.assigned_people[]`, showing: apartment address, issue type, instructions from the solution card, and current status.
   * As they execute the job, they tap to advance the status through the pipeline:

     | Status | Meaning |
     |---|---|
     | `assigned` | Job created, worker notified |
     | `en_route` | Worker confirmed they are heading to the building |
     | `in_apartment` | Worker is on site, work in progress |
     | `fixed` | Work completed, resolution notes entered |
     | `blocked` | Worker cannot complete (e.g., part unavailable, access denied) |
     | `parts_ordered` | Partial fix; follow-up visit scheduled |

   * Status updates flow through `PATCH /api/v1/dispatches/{id}/status` → FastAPI state machine → ClickHouse `field_dispatches` table — and are **immediately visible** in the Supervisor/Landlord Dashboard (**Tab 2** for landlord-approved dispatches, **Tab 3** for auto-resolved dispatches) on the next 3–5 s poll.
   * If a worker marks a job `blocked`, the backend automatically transitions the case back to `awaiting_landlord_decision` and surfaces it in Tab 1.

3. **Mandatory Structured Resolution Record in the Database**
   * To mark a job `fixed`, the field worker must complete a short structured form in the portal:
     * **Root cause found** (free text)
     * **Work performed** (dropdown + notes)
     * **Parts replaced / ordered** (item + cost + ETA if ordered)
     * **Actual cost (EUR)**
     * **Follow-up needed?** (yes/no + scheduled date)
   * Submitting the form writes the resolution record to `field_dispatches.resolution_notes` and `resolved_by[]` and fires the **Process 5** closure gate.

---

---

### Process 5 · Closed-Loop Verification, Guest Follow-Up & Knowledge Sync (Enhancement)

Derived directly from `HOW_WE_WORK.md` (*"Only when the fix is confirmed and the guest has been told. A refund alone does not close a case"*):

1. **Two-Step Closure Gate**
   * A field resolution moves the case to `awaiting_verification`—**not** `closed`.
   * The system automatically sends (or queues for one-click send) the resolution update to the guest in their `preferredLanguage` (via voice callback, app notification, or channel message) and asks for confirmation (e.g., *"Heating is restored / New apartment code is ready—can you confirm everything is working?"*).
   * Only when **fix is verified AND guest is informed/confirmed** does the case transition to `closed`.
2. **Live Knowledge & Asset Synchronization**
   * When a technician or ops update changes physical apartment reality (e.g., router changed to `FRITZ!Box 5590`, washing machine `out_of_order`, new monthly building door code `8124#`), the system automatically updates `units.equipmentAndAmenities` and flags/updates stale `knowledge` entries—so the Layer 1 Voice & Text AI never repeats outdated instructions to the next guest.
3. **Dynamic Event Re-Evaluation (Reactive State Machine)**
   * If a new event arrives mid-case (modeled in `SITUATIONS.md` under `whatCanStillHappen`—e.g., a part won't arrive until Monday, a guest threatens a review at 15:00, a new Expedia booking creates a double booking, or a smart lock drops to 5%), the background agent crew automatically **re-opens or updates the active case** and generates fresh **Top-3 mitigation options** for the supervisor/landlord dashboard.

---

## 4. Database State Machine & Core Data Model (POC Schema)

To support real-time updates between the Guest Voice & Text UI, Background Agents, Supervisor/Landlord Dashboard, and Field Teams (e.g., ClickHouse / analytical store + transactional app DB), every incident flows through a unified state machine:

```mermaid
stateDiagram-v2
    [*] --> intake: Guest submits problem (voice or text)
    intake --> self_resolved: AI verifies & guest confirms
    intake --> analyzing_agents: Needs decision / dispatch
    analyzing_agents --> awaiting_landlord_decision: Top 3 options written to DB
    awaiting_landlord_decision --> dispatched: Supervisor/Landlord selects 1 option
    dispatched --> in_progress_field: Teams assigned & on site
    in_progress_field --> analyzing_agents: New blocker / border event (e.g. part delay)
    in_progress_field --> awaiting_guest_confirmation: Fix & people recorded in DB
    awaiting_guest_confirmation --> closed: Guest notified & fix confirmed
    self_resolved --> [*]
    closed --> [*]
```

### Core Tables Written & Read by the Processes

| Table / Entity | Written By | Read By | Key Fields |
|---|---|---|---|
| `people_snapshot` | `people.json` Seed Loader & HR / Ops updates | Resource Availability Agent & Dispatcher | `person_id`, `name`, `department`, `city`, `languages[]`, `shift_availability`, `experience_tags[]`, `is_available`, `updated_at` |
| `cases` | Intake Agent / Border Detector / Field Teams | All Dashboards & Agents | `case_id`, `unit_id`, `reservation_id`, `source_channel`, `urgency`, `status`, `root_cause_type` (`unit`/`building`/`calendar`), `owner_consent_required`, `owner_consent_at`, `selected_option_id`, `closed_at` |
| `guest_interactions` | Guest Voice & Text Web App (STT/TTS + Text) | Background Agents & Landlord Dashboard | `interaction_id`, `case_id`, `input_mode` (`voice`/`text`/`voice_fallback_text`), `language`, `raw_or_transcript_native`, `text_en`, `extracted_entities`, `audio_ref` (nullable), `attachments[]`, `self_resolved` |
| `case_solutions` (Top 3) | Solution Synthesizer Agent | Supervisor / Landlord Dashboard | `solution_id`, `case_id`, `trace_id`, `rank` (`1..3`), `title`, `strategy`, `rationale`, `ruled_out_notes`, `estimated_cost_eur`, `eta`, `required_teams`, `assigned_people[]` (`person_id`, `name`, `expertise`, `due_at`), `requires_owner_consent`, `draft_guest_msg`, `is_selected`, `selected_by`, `decision_note`, `selected_at` |
| `agent_reasoning_traces` | Background Agent Crew | Supervisor / Landlord Dashboard & Audit Log | `trace_id`, `case_id`, `trigger_event`, `thinking_summary`, `agent_steps[]` (`agent_name`, `finding`, `rules_applied[]`, `evidence_refs[]`), `ruled_out_options[]`, `created_at` |
| `field_dispatches` | Dispatch Engine & Field Teams | Dashboard, Cleaning/Repair Plan | `dispatch_id`, `case_id`, `department`, `assigned_team`, `assigned_people[]`, `scheduled_at`, `status`, `resolution_notes`, `actual_cost_eur`, `resolved_by[]`, `resolved_at` |
| `external_signals` | Email Ingestor & Lock Telemetry | Context Agent & Border Detector | `signal_id`, `signal_type` (`email`/`lock_battery`/`calendar_overlap`), `raw_ref`, `linked_unit_id`, `processed`, `created_case_id` |

---

## 5. Proactive "Border-Case" Detection Processes (Alert Only If Needed)

Beyond reacting to guest voice calls and text messages, background watchers continuously scan the database for **border cases**—preventing emergencies before the guest complains:

| Border Case Detected in Data | Signal Combination | Proactive Process Triggered |
|---|---|---|
| **Imminent Midnight Lockout (`S02`)** | `smart_locks.batteryLevel <= 15%` (`Lindenhof 11` is at `9%`) + arrival today at `23:30` (night-phone hours) | Auto-open high-priority case at `10:00`, propose Top-3 options (urgent battery swap before 18:00 vs. pre-send bike-room backup key code + assign Marek) |
| **Double Booking (`S08`)** | Two non-cancelled, `paid` reservations overlapping in `Kanalblick Work and Stay` (`Dec 3–6` & `Dec 4–7`) | Auto-alert `Central Ops` & Supervisor days ahead with Top-3 relocation options before check-in messages fire automatically |
| **Unlinked Building Outage Email (`S04`)** | Unread email (`Wartungsarbeiten Heizung Vorderhaus` 08:00–16:00) + active in-stay & tonight arrivals in Lindenhof front building | Link email to building units (`unt-6afae923ccc8`, `unt-04d1cfc2733a`), proactively notify guests, pause redundant technician dispatch |
| **Door Code Rotation (`S05`)** | Unread email (`Neuer Türcode Am Kanalbogen 7 ab 01.12.2026: 8124#`) + active stay crossing Dec 1 (`Carlos Medina`) | Flag `kne-703be3faee5d` stale, generate updated check-in/code push for all Kanalblick stays crossing midnight Dec 1 |
| **Cross-Stay Chronic Unit Pattern (`S11`, `S03`, `S01`)** | Keyword/semantic match to prior stay complaint on same unit (e.g., *"itchy sheets"* → *"bed bugs"*, prior `F.28` boiler, prior mould) | Boost severity score automatically, attach past maintenance notes/invoices to the landlord's Top-3 decision brief |
| **Unkept Compensation Promise (`S12`)** | Past guest (`Owen Garrity`) mentions unfulfilled promise + Airbnb review window expires tonight | Escalate straight to `Guest Experience` with pre-calculated refund options (e.g., 25% / 40% / voucher) before 21:30 review deadline |
| **Tight Turnover Collision (`S05`, `S06`)** | Delayed checkout / late cleaner start (`12:00` instead of `11:00`) + early check-in request with toddler & dog (`Emma Berger`) | Alert `Sauber & Co` + `Guest Comm` to coordinate café luggage drop, alternative unit check, or priority clean |
