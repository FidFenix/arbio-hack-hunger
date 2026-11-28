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

This **Proof of Concept (POC)** unifies all three track layers into a **two-sided, database-backed Web Application** powered by a **background multi-agent pipeline**:

1. **Guest Voice & Text Web App (Layer 1 — Intake & Self-Service):** The guest can speak their problem by voice *or* type it via text chat in their native language (with automatic text fallback if microphone access, network bandwidth, or Speech-to-Text fails). Simple, verified issues are resolved autonomously on the spot; complex or physical issues are captured with full context and escalated without forcing the guest to repeat themselves.
2. **Background Multi-Agent Reasoning Engine (Layer 2 — Context & Top-3 Synthesis):** Specialized agents cross-reference the live voice transcript or text message against reservation data, unit equipment status, smart-lock telemetry, ops emails, team availability, and historical stay threads—then generate and persist the **best 3 actionable solutions** to the database.
3. **Supervisor / Landlord Decision & Dispatch Dashboard (Layers 2 & 3 — Human-in-the-Loop & Execution):** A separate real-time web dashboard displays incoming cases, AI-surfaced border cases/anomalies, and the **3 AI-generated solution options**. The supervisor/landlord selects the preferred option, which immediately dispatches the right teams to the building, tracks field execution in the apartment, records the responsible people and resolution in the database, and closes the loop with the guest.

---

## 2. End-to-End Web Application Process Flow

```mermaid
flowchart LR
    G["Guest Voice & Text Web UI<br/>(Mic STT/TTS + Text Chat Fallback)"] -->|"1. Voice or text problem + booking context"| T["Agent 1: Intake & Self-Service Router"]
    T -->|"Verified FAQ / Safe self-fix"| R1["Autonomous Voice / Chat Resolution<br/>+ Log Closed Case in DB"]
    T -->|"Needs physical action, move,<br/>approval, or compensation"| Crew["Background Multi-Agent Crew<br/>(Context, SOP, Resource, Synthesizer)"]
    DB[("Operational Database<br/>Cases, Top-3 Solutions,<br/>Dispatches, Audit Log")]
    Crew -->|"2. Persist Incident +<br/>Best 3 Solutions"| DB
    DB -->|"3. Real-time feed"| Dash["Supervisor / Landlord Dashboard<br/>(Review Context & Top-3 Cards)"]
    Dash -->|"4. Landlord chooses 1 option<br/>(+ digital consent if over budget)"| Dispatch["Automated Team & Field Dispatch<br/>(Prop Mgmt, Cleaners, Techs, Central Ops)"]
    Dispatch -->|"5. Field fix in apartment +<br/>log people & outcome"| DB
    DB -->|"6. Verify fix & notify guest<br/>(Voice / Text / Channel + KB Sync)"| Close["Case Verified & Closed"]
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
3. **Resource, Calendar & People Availability Agent**
   * Queries `reservations.json`, `cleaning_and_repairs.json`, and `people.json` to verify which **internal employees** (`Lena`, `Tomás`, `Aylin`, `Marek`, `Jonas`, `Sophie`, `Katharina`, `Stefan`, etc.), **cleaning partners** (`CleanCrew Berlin`, `Sauber & Co Wien`), and **external technicians** (`Haustechnik Kowalczyk`, `ElektroBlitz Berlin`, `Installateur Wagner`, `Schädlingsfrei Wien`) are available at the current day/hour and speak the required language (`de`, `en`, `pl`, `hr`, `it`, `fr`, `es`, `tr`).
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

### Process 3 · Supervisor / Landlord Decision Dashboard

**Actor:** Supervisor (Operations Lead / Property Manager) and/or Apartment Landlord (Owner)  
**Interface:** Real-Time Ops & Landlord Web Dashboard (fed directly by DB updates)

1. **Live Queue & Border-Case Alerting ("Alert only if needed")**
   * Smooth automated stays stay hidden from the critical queue. The dashboard surfaces only **active cases needing decisions** and **AI-detected border cases** (see Section 5), sorted by composite urgency score (safety/health, active in-stay, late check-in tonight, review deadline, double booking).
2. **Single-Screen Decision Brief & Agent Reasoning Traceability**
   * Clicking an incident displays:
     * **Voice Recording / Transcript or Text Chat Log** (including input mode, attachments, and auto-translated summary)
     * **Root-Cause Context Card:** Linked unit, reservation dates, payment state, smart-lock battery/state, recent maintenance history, and matched unread ops emails (e.g., *"Hausverwaltung notice: central heating pump work today 08:00–16:00"*).
     * **"How the Agents Thought" Summary Panel:** Transparent, human-readable trace of the multi-agent reasoning—showing each agent's conclusion (`Context & Memory`, `SOP & Policy`, `Resource Availability`), clickable **evidence citations** (source emails, past stays, repair logs, flagged stale KB entries), why the 3 options were selected, and what alternatives were ruled out.
     * **The 3 AI-Generated Solution Cards** side by side with cost, ETA, assigned team/person preview, policy compliance check, and per-option pros/cons.
3. **One-Click Selection, Digital Consent & Decision Audit Trail**
   * The supervisor or landlord compares the 3 options, optionally adds a **decision rationale / instruction note** or edits compensation/budget, and clicks **"Approve & Dispatch Option X"**.
   * Selecting an option writes an immutable decision audit entry to the database capturing **who decided** (`supervisor` / `landlord`), **when**, **which `trace_id` / AI reasoning snapshot they approved**, **any manual overrides**, and **written owner consent**—providing full end-to-end traceability before triggering **Process 4**.

---

### Process 4 · Automated Team Dispatch, Field Execution & Resolution Recording

**Actor:** Dispatched Teams (`Property Management`, `CleanCrew` / `Sauber & Co`, `Technicians`, `Central Ops`, `Guest Experience`)  
**Interface:** Team / Field Execution View in the Web App (plus outbound notifications)

1. **Automated Work Breakdown & Assignment**
   * Based on the chosen solution, the backend automatically creates linked **Job/Task records** in the database and routes them to the right team and qualified person (matching `city`, `department`, `availability`, and `languages`):
     * *Example (Bed bugs in Stadtbahn Studio):* `Property Management AT` (`Katharina Gruber` / `Stefan Huber`) contacts owner `Herbert Lechner` (who requires entering with him per KB `kne-5a470477d5d1`), `Guest Experience` processes hotel/refund for `Chloé Laurent`, `Central Ops` blocks calendar and handles tomorrow's arrival (`Mateusz Wójcik`), and `Schädlingsfrei Wien` gets the 2-visit pest treatment job.
     * *Example (Midnight lock battery critical in Lindenhof 11):* `Property Management DE` (`Sophie Wendt`) gets an urgent battery-swap job before `23:30` arrival, or `Marek Nowak` (night phone) receives the key-box backup code ready on one click.
2. **Field Execution in the Building / Apartment**
   * Assigned teams arrive at the building/apartment, perform the repair, cleaning, battery change, key reset, or inspection, and update the job in real time (`assigned` → `en_route` → `in_apartment` → `fixed` / `parts_ordered`).
3. **Mandatory Structured Resolution Record in the Database**
   * To complete a field job, the team records in the database:
     * **Who solved it:** Exact technician/cleaner/employee IDs & external company involved
     * **What was done:** Root cause found, work performed, parts ordered/replaced, actual cost, and verification photos
     * **Follow-up dependencies:** Whether another visit is needed (e.g., *"part arrives Monday"*, *"14-day pest follow-up"*, *"backup key must be returned at next cleaning"*)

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
| `cases` | Intake Agent / Border Detector / Field Teams | All Dashboards & Agents | `case_id`, `unit_id`, `reservation_id`, `source_channel`, `urgency`, `status`, `root_cause_type` (`unit`/`building`/`calendar`), `owner_consent_required`, `owner_consent_at`, `selected_option_id`, `closed_at` |
| `guest_interactions` | Guest Voice & Text Web App (STT/TTS + Text) | Background Agents & Landlord Dashboard | `interaction_id`, `case_id`, `input_mode` (`voice`/`text`/`voice_fallback_text`), `language`, `raw_or_transcript_native`, `text_en`, `extracted_entities`, `audio_ref` (nullable), `attachments[]`, `self_resolved` |
| `case_solutions` (Top 3) | Solution Synthesizer Agent | Supervisor / Landlord Dashboard | `solution_id`, `case_id`, `trace_id`, `rank` (`1..3`), `title`, `strategy`, `rationale`, `ruled_out_notes`, `estimated_cost_eur`, `eta`, `required_teams`, `suggested_people`, `requires_owner_consent`, `draft_guest_msg`, `is_selected`, `selected_by`, `decision_note`, `selected_at` |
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
