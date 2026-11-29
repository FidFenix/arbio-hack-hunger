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

1. **Guest Mobile App — Gradium Real-Time Voice, Video, Pictures & Text (Layer 1 — Intake & Self-Service):** Built in **React Native (Expo)** with **Gradium** real-time multilingual STT/TTS for voice communication, `expo-camera` for video, `expo-image-picker` for pictures, and automatic text fallback if mic/camera permissions or bandwidth fail. **Gradium** transcribes & speaks replies in real time while **Gemini 2.5 Flash** analyzes uploaded video/pictures natively.
2. **Background Multi-Agent Reasoning Engine (Layer 2 — Context, Auto-Assignment & Top-3 Synthesis):** Specialized agents cross-reference the live voice transcript or text message against reservation data, unit equipment status, smart-lock telemetry, ops emails, team availability/experience in `people_snapshot`, and historical stay threads—then generate and persist the **best 3 actionable solutions** (with pre-assigned people and reasoning traces) to ClickHouse.
3. **Supervisor / Landlord Four-Tab Decision Dashboard (Layers 2 & 3 — Human-in-the-Loop & Oversight):** A separate real-time web dashboard with **four tabs**:
   * **Tab 1 — Live Issues & Agent Proposals:** Incoming issues in real time, live guest conversation updates (before, during, and after the issue), agent reasoning traces, and the **3 AI-generated solution cards** with automatically pre-assigned people.
   * **Tab 2 — Active Decisions & Field Updates:** Current decisions **already made** by the supervisor/landlord that are actively being executed—showing the approved option, dispatched people, and live status/notes from the field workers fixing the issue (`assigned → en_route → in_apartment → fixed / blocked`).
   * **Tab 3 — Auto-Resolved by Agents:** Pure self-service issues solved autonomously by AI (verified by `AutonomyConfidenceJudgeAgent` with **`accuracy_score > 95%` and no field worker needed**), persisted in ClickHouse with the accuracy score, reasoning summary, and guest confirmation (auto-escalates to Tab 1 with full history if the guest still has a problem).
   * **Tab 4 — History & Audit:** Closed-case archive, immutable decision audit timeline, and knowledge-sync log.
4. **Field Worker Mobile App (Layer 3 — Execution, Landlord Chat & Job Closure):** A dedicated **React Native (Expo)** mobile app (`frontend/field_app/`) for cleaners, technicians, and property managers to view their assigned jobs, **chat directly with the landlord** (to report updates, photos, or blockers when a problem cannot be solved), update status (`assigned → en_route → in_apartment → fixed / blocked`), and finish/close completed jobs.

---

## 2. End-to-End Web Application Process Flow

```mermaid
flowchart LR
    G["Guest Mobile App (React Native · Expo)<br/>Gradium Voice + Video (expo-camera)<br/>+ Pictures (expo-image-picker) + Text Fallback"] -->|"1. Voice/video/photo/text + booking context"| T["Agent 1: IntakeTruthCheckAgent (Gradium + Gemini 2.5 Flash)"]
    T -->|"AutonomyConfidenceJudge:<br/>Accuracy > 95% AND no field worker"| R1["Autonomous Voice / Chat Reply<br/>(Awaiting Guest Confirmation)"]
    R1 -->|"Guest confirms fixed"| AutoDone["Persist self_resolved in ClickHouse (Tab 3)"]
    R1 -->|"Guest still has problem"| Crew
    T -->|"Accuracy <= 95% OR<br/>field worker / move / consent needed"| Crew["Background Multi-Agent Crew<br/>(ContextPolicy, ResourceReasoning, ProposalRanker)"]
    DB[("ClickHouse Warehouse<br/>Cases, Top-3 Solutions, people_snapshot,<br/>Reasoning Traces, Dispatches, Audit Log")]
    Crew -->|"2. Persist Incident +<br/>Best 3 Solutions + Pre-Assigned People"| DB
    DB -->|"3. Real-time feed (3s poll)"| Dash["Supervisor / Landlord Dashboard (4 Tabs)<br/>Tab 1: Live Issues + Top-3 + Guest Feed<br/>Tab 2: Active Decisions + Field Updates<br/>Tab 3: Auto-Resolved + Team Status<br/>Tab 4: History & Audit"]
    Dash -->|"4. Landlord chooses 1 option<br/>(+ digital consent if over budget)"| Dispatch["Automated Team & Field Dispatch<br/>(Prop Mgmt, Cleaners, Techs, Central Ops)"]
    Dispatch -->|"5. Field Worker Mobile App (5s poll)<br/>Gradium voice/chat, status & resolution"| DB
    DB -->|"6. Verify fix & notify guest<br/>(Voice / Text / Channel + KB Sync)"| Close["Case Verified & Closed (Tab 4)"]
```

---

## 3. Detailed Core Processes

### Process 1 · Guest Video, Voice & Text Intake & Autonomous Triage (React Native Expo App)

**Actor:** Guest (in-house, arriving, pre-arrival, or post-checkout)  
**Interface:** Guest Mobile App (`frontend/guest_app/` — React Native Expo with `expo-camera` video recording, `expo-av` voice capture, always-available text chat fallback, and reservation verification)

1. **Session & Context Binding**
   * The guest opens the app (via booking link or QR code in the apartment) and authenticates with booking reference/unit or reservation ID.
   * The app loads the guest's `preferredLanguage` (`en`, `de`, `fr`, `it`, `es`), active `reservation`, `unit` profile, and `smart_locks` state.
2. **Multimodal Input: Video & Voice Capture with Seamless Text Fallback**
   * **Video & Picture Mode (`expo-camera` + `expo-image-picker`):** The guest records a short video clip or **takes/uploads one or more pictures** from their camera or gallery (e.g., boiler LCD showing `F.28`, bathroom mould, mattress bites, broken fixture). Files upload to FastAPI → **GCS** (storing only `media_urls[]` in ClickHouse), are analyzed natively by **Gemini 2.5 Flash** (extracting visual cues + spoken transcript in one call), and render inline inside the Landlord's chat panel.
   * **Voice & Text Mode (`expo-av` + Chat Fallback):** Voice recording and a text chat box are always available alongside video/pictures. If camera/mic permissions are denied or mobile bandwidth is weak (e.g., late-night `8%` battery in `S02`), the guest seamlessly falls back to text input without losing session state.
   * **Unified Extraction:** Video, voice, and text flow into the same multimodal NLU extractor to identify **issue category**, **visual & safety cues** (error codes on displays, mould/leak severity, child/asthma/locked out/gas), **affected equipment**, and **guest intent** (fix, move, refund, late checkout, extra item).
3. **Strict Autonomous Resolution Gate (`AutonomyConfidenceJudgeAgent`: `> 95%` Accuracy AND No Field Worker Needed)**
   * Before answering, `IntakeTruthCheckAgent` **validates `knowledge_base` entries against live system truth** (preventing stale auto-replies—e.g., never instructing a guest to restart a `Vodafone Station` when `cleaning_and_repairs` shows it was replaced by a `FRITZ!Box 5590 Fiber`, and never claiming a washing machine is available when `equipmentAndAmenities` marks it `out_of_order`).
   * **Independent Judge Verification (`AutonomyConfidenceJudgeAgent`):** A separate verifier agent evaluates the draft answer against live ClickHouse truth, safety/vulnerability cues, and physical-action requirements to compute **`accuracy_score` (`0–100%`)** and **`requires_field_worker` (`true/false`)**.
   * **Autonomous Reply Allowed IF AND ONLY IF (`accuracy_score > 95%` AND `requires_field_worker == false`):**
     * Examples: verified Wi-Fi password, Sunday shop rules, travel cot location, luggage storage, valid door code, simple verified reset instructions.
     * The agent replies autonomously in the guest's `preferredLanguage` (via **Gradium TTS** + on-screen chat card) and sets `cases.status = 'ai_self_service_attempt'`.
     * **If the guest confirms the problem is solved:** The system persists the completed case in ClickHouse (`cases.status = 'self_resolved'`, `accuracy_score`, `closed_at`, plus `guest_interactions`, `agent_reasoning_traces`, `agent_memory`, and `case_events_log`) so the landlord can still inspect everything solved autonomously in **Tab 3 — Auto-Resolved by Agents** (zero human workload).
     * **If the guest replies that they still have the problem** (e.g., *"We reset the boiler and it shows F.28 again"*): The case immediately transitions to `analyzing_agents` and is derived to the **Supervisor/Landlord Dashboard (Tab 1)** with the **entire prior AI ↔ Guest conversation history** attached so the landlord can make an informed decision without making the guest repeat themselves.
   * **Immediate Escalation (`accuracy_score <= 95%` OR `requires_field_worker == true`):**
     * Whenever accuracy is `<= 95%` or a physical field worker, relocation, refund, owner consent, or uncertain diagnosis is needed, the judge blocks autonomous close—the system acknowledges empathy, provides safe containment tips (e.g., hallway electric heater), and triggers **Process 2** (`analyzing_agents` → **Landlord Tab 1**).

---

### Process 2 · Background Multi-Agent Reasoning & Top-3 Solution Synthesis

**Actor:** Background Agent Crew (asynchronous, event-driven)  
**Trigger:** Escalated voice, video, photo, or text incident, unread guest message, or proactive border-case alert

Instead of dumping raw chat logs onto an operator, a coordinated group of agents investigates all data sources in parallel and produces the **best 3 distinct, executable solutions**:

1. **`ContextPolicyAgent` (Cross-Stay Memory, SOP/Ownership & Relocation Inventory)**
   * **Cross-Stay & Email Memory:** Pulls the full guest thread (`conversations.json`), unit equipment & `building_part` (`units.json`), smart-lock status & battery (`smart_locks.json`), and **unlinked ops emails** (`emails.json`) matched by address, building, or owner name—scanning chronological unit history for recurring or precursor signals (e.g., prior guest reporting *"itchy bed sheets / red spots"* 9 days before bed bugs in `Stadtbahn Studio`, or Nov 12 `F.28` repair `jobId 31360996` in `Lindenhof Loft 31`).
   * **SOP, Ownership & Policy (`HOW_WE_WORK.md`):** Determines fault ownership (`unit`/`owner` vs. building `Hausverwaltung`), SLA urgency (`Urgent` at once, `High ≤ 2h`, `Medium` same day, `Low ≤ 24h`), owner consent gates (`owner_budget_limit_eur`), and compensation rules (*fix first, compensate second*).
   * **Relocation Inventory:** Checks replacement flats in strict priority order (same building & type → same building equal/better → nearby same category → anywhere in city) with capacity/pet constraints.
2. **`ResourceReasoningAssignAgent` (ClickHouse Grounded Reasoning + Tavily Online Fallback)**
   * **Grounded ClickHouse Lookup (`< 10 ms`):** Queries `people_snapshot` (seeded from `people.json`) joined with active `field_dispatches` to score candidates by `(city_match, shift_availability, experience_match, language_match)` and live workload.
   * **External Specialist Fallback (`tavily-python`):** If **no internal employee or contracted partner** is available/qualified in ClickHouse for the issue, the agent searches online via **`tavily-python`** for local emergency specialists (e.g., 24h heating/locksmith/pest vendors near the apartment's postal code), extracts their expertise, hours, and contact info/URL, and tags them as `source = "external_web_tavily"`.
   * **Contextual Assignment Reasoning:** Reasons over the ClickHouse pool (or Tavily-discovered specialists) against the specific guest issue, time of day, owner-entry rules, and specialist fit—then hands them to `ProposalRankerAgent` to be **evaluated, scored, and ranked** alongside relocation or scheduled-partner options.
   * Writes the **selected `assigned_people[]` (with `source`, `expertise`, `due_at`, `contact_ref`) and assignment rationale** into `case_solutions` and `agent_reasoning_traces`, which the Supervisor/Landlord sees pre-filled on each solution card in Tab 1 (with an *"External Web Match (Tavily)"* badge when sourced online and an override dropdown before approving).
3. **`ProposalRankerAgent` (Top-3 Synthesis, High-to-Low Scoring Algorithm, Reasoning Trace & DB Write)**
   * Synthesizes, filters, scores (`0–100`), and **strictly ranks 3 distinct solutions from highest to lowest** (`rank 1` highest → `rank 3` lowest) using the weighted multi-criteria algorithm in `AGENTS.md` (with safety-cue weight boost, Tavily uncontracted-vendor adjustment, `agent_memory` landlord preference adjustment, safety-first tie-breaking, and strategy diversity—typically spanning **Option 1 — Fast Containment / Immediate Repair**, **Option 2 — Relocation / Alternative Fulfillment**, **Option 3 — Scheduled Standard Fix + Partial Refund**, or an **"Ask Guest / Request More Info"** clarification option).
   * Each option includes:
     * Clear title, `score_breakdown`, & rationale
     * Target **teams & specific people** (`assigned_people[]` with `source`, `expertise`, `due_at`)
     * Estimated **cost** (e.g., weekend surcharge vs. weekday rate) and **ETA**
     * **Owner consent required?** (`true/false`) & **Calendar impact** (e.g., block unit, move cleaning job)
     * Pre-drafted **guest communication** in the guest's language + **owner/partner message** if needed
   * **Generates an "Agent Thinking Summary" (Reasoning Trace)** for the Supervisor/Landlord:
     * **Per-Agent Findings Summary:** Concise bullet trail of what `ContextPolicyAgent` and `ResourceReasoningAssignAgent` observed (e.g., *"ContextPolicyAgent linked Nov 12 `jobId 31360996` + 4,380 EUR quote and ruled out `Vorderhaus` email `9acba215`; ResourceReasoningAssignAgent ruled out Mon–Fri `Jonas Albrecht` and assigned on-call `Sophie Wendt` + `Haustechnik Kowalczyk`"*).
     * **Evidence Citations:** Exact record IDs (`reservation_id`, `email_id`, `job_id`, `smart_lock_id`, stale `knowledge_id`, Tavily URLs) supporting the diagnosis.
     * **Ranking & Ruled-Out Alternatives:** Explains why Option 1 ranks above Options 2 and 3, and why certain paths were discarded (e.g., *"Autonomous reset skipped: guest already confirmed reset failed twice"*).
   * Writes the **Case record**, **Agent Reasoning Trace**, **Updated `agent_memory`**, and **3 Candidate Solutions** into **ClickHouse**.

#### Example of AI-Generated Top-3 Solutions in the Database (Boiler `F.28` — `Lindenhof Loft 31`)
| Option | Strategy | Teams & People Involved | Cost & Consent | Trade-off |
|---|---|---|---|---|
| **Option 1 (Recommended)** | Emergency technician dispatch today + temporary heating bridge / hotel backup if unfixable | `Property Management DE` (`Jonas Albrecht`), `Haustechnik Kowalczyk`, `Guest Comm` | ~180 EUR call-out + hours; check owner budget limit (`Lindenhof Grundbesitz GmbH`) | Fastest attempt to restore heat for family with 2-year-old; risks part delay until Monday |
| **Option 2** | Proactive move to available equal/better unit (or hotel night if full) + schedule Monday repair | `Central Ops` (`Priya Menon`), `Guest Experience` (`Felix Brandt`), `CleanCrew Berlin` | Relocation / hotel cost + Monday normal-rate tech | Guarantees warm sleep tonight; avoids cold-stay escalation and 2-star review risk |
| **Option 3** | Deliver 2nd electric heater immediately + Monday 08:00 technician + proactive partial refund | `Property Management DE` (`Sophie Wendt`), `Haustechnik Kowalczyk`, `Guest Experience` | Low repair cost + ~25–40% stay refund | Lower immediate outlay, but high discomfort & cancellation risk for toddler family |

---

### Process 3 · Supervisor / Landlord Decision Dashboard (Four Tabs)

**Actor:** Supervisor (Operations Lead / Property Manager) and/or Apartment Landlord (Owner)  
**Interface:** Real-Time Ops & Landlord Web Dashboard — React SPA (`/landlord`, Vite + Tailwind + TanStack Query) with **four clearly separated tabs** and flicker-free background polling so the landlord's chat replies, Re-Analyze notes, and scroll position are never interrupted.

---

#### Tab 1 — "Live Issues & Agent Proposals" (Landlord Decision Required)

This tab is the **main command centre** for cases that require a human decision before anyone is dispatched.

1. **Real-Time Incoming Issue Queue (polls every 3 s)**
   * Displays active cases in `analyzing_agents` (with a live *"Agents working…"* status pill) and `awaiting_landlord_decision`, sorted by composite urgency score (safety/health cues first, then active in-stay, tonight arrivals, review deadline, double booking).
   * Smooth automated stays and already-approved cases are hidden from this queue.
   * Each row shows: unit, guest name, language flag, issue summary, severity badge, and time since intake.

2. **Case Detail Panel — Live Agent Progress, Context, Guest Chat & AI Proposals (opens on row click)**

   **0. Live Orchestrator Progress Feed (while agents are working)**
   * Whenever a case is in `analyzing_agents` (on initial intake, after the landlord clicks **Re-Analyze**, or after a field worker marks a job `blocked`), Tab 1 opens an SSE stream (`GET /api/v1/cases/{id}/progress/stream`) showing each step the `OrchestratorAgent` and sub-agents take in real time (e.g., *"Hydrating case & landlord memory…"* → *"ContextPolicyAgent: Linked Nov 12 F.28 repair; ruled out Vorderhaus email"* → *"ResourceReasoningAssignAgent: Checked Berlin Sat shifts — Sophie Wendt + Haustechnik Kowalczyk"* → *"ProposalRankerAgent: Scoring Top 3 options…"*), then smoothly reveals the 3 proposal cards once ready.

   **a. Interactive Guest ↔ Landlord Chat Panel (live, polls every 3 s)**
   * A chronological, **two-way chat stream** showing all `guest_interactions` linked to this `case_id` (*before*, *during*, and *after* the issue was logged), clearly labeled by sender (`guest`, `ai_agent`, `landlord`).
   * **Direct Landlord Voice & Text Reply:** Includes a reply input box and **Gradium real-time voice mic/TTS button** so the supervisor/landlord can speak or type directly back and forth with the guest (auto-translated and spoken via Gradium TTS in the guest's `preferredLanguage`). Sent replies write to `guest_interactions` and appear in the Guest Mobile App within 2 s.
   * New guest arrivals trigger a non-intrusive toast (*"New guest message — context updated"*) without resetting the landlord's current view.
   * Each entry shows: timestamp, sender role, input mode (`video` / `image` / `voice` / `text` / `fallback_text`), native language, auto-translated English summary, and inline `<video>` / `<audio>` / `<img>` players (loaded from GCS `media_urls[]`).

   **b. Root-Cause Context Card**
   * Linked unit, reservation dates, payment state, smart-lock battery/state, recent maintenance history, and matched unread ops emails (e.g., *"Hausverwaltung notice: central heating pump work today 08:00–16:00"*).

   **c. "How the Agents Thought" — Reasoning Trace Summary Panel**
   * Transparent, human-readable trace of the multi-agent reasoning pulled from `agent_reasoning_traces`:
     * **Per-agent finding bullets:** what `ContextPolicyAgent` and `ResourceReasoningAssignAgent` each observed (e.g., *"ContextPolicyAgent linked Nov 12 `jobId 31360996` + 4,380 EUR quote, ruled out `Vorderhaus` email `9acba215`, and confirmed owner consent needed; ResourceReasoningAssignAgent ruled out Mon–Fri `Jonas Albrecht` and assigned on-call `Sophie Wendt` + boiler specialist `Haustechnik Kowalczyk`"*).
     * **Evidence citations:** clickable record IDs (`reservation_id`, `email_id`, `job_id`, `smart_lock_id`, stale `knowledge_id`) linking to source records.
     * **Ranking rationale:** why Option 1 is recommended over Options 2 and 3, and which paths were ruled out (e.g., *"Autonomous reset skipped: guest confirmed reset failed twice"*).

   **d. Three AI-Generated Solution Cards (side by side) — Including "Ask for More Info" Options**
   * Each card shows: title, strategy rationale, estimated cost & ETA, policy compliance badge, and pros/cons.
   * **Clarification / Information-Gathering Options Allowed:** One of the 3 suggested options may explicitly be an **"Ask Guest / Request Additional Information"** action (e.g., *"Ask Anna to send a photo of the boiler pressure gauge or confirm if hot water works in the kitchen before dispatching"*). Approving this option sends the pre-drafted question directly into the Guest ↔ Landlord chat and keeps the case active awaiting the guest's reply.
   * **Automatically pre-assigned people are shown on each suggested action card** — the Resource Reasoning Agent has already queried `people_snapshot` and reasoned over skills, workload, and constraints to write `case_solutions.assigned_people[]` (`{person_id, name, role, expertise, due_at}`). Each card clearly displays **who will be dispatched**, their **expertise** (when available in `people_snapshot`, e.g., *Heating & Boiler Specialist*), and their **due time** (e.g., *Due today 21:30* or *Before 23:30 arrival*)—no manual lookup is needed.
   * The landlord may **override** the pre-suggested people (e.g., swap a technician) using a dropdown populated from the same `people_snapshot` query before approving.

   **e. Landlord Context & Iterative Agent Re-Analysis Box**
   * Below the 3 solution cards, a dedicated **text area** allows the supervisor/landlord to provide additional context, constraints, or instructions that the agents didn't know (e.g., *"The owner just called me and capped the weekend repair at 150 EUR — prioritize relocation"* or *"Try a locksmith in Prenzlauer Berg instead"*).
   * Clicking **"Submit Context & Re-Analyze"** persists the landlord's note, transitions the case back to `analyzing_agents`, and triggers the `OrchestratorAgent` to generate a **fresh Top-3 set** incorporating the new context. This refinement loop can repeat as many times as needed until the landlord approves a solution or assigns someone.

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

2. **Live Updates & Private Chat with the People Fixing the Issue**
   * Clicking a case shows the real-time execution feed from `field_dispatches` (updated via the **Field Worker Mobile App**):
     * **Live Status Pipeline:** `assigned → en_route → in_apartment → fixed` / `parts_ordered` / `blocked`, with exact timestamps for each transition.
     * **Assigned People & Contact:** Exact employees/technicians/cleaners dispatched (`assigned_people[]`) and their ETA.
     * **Private Field Worker ↔ Landlord Chat (`dispatch_messages`):** Two-way chat right inside Tab 2 so the landlord and field worker can exchange updates, diagnostic photos, or coordinate when an issue cannot be solved on site—kept strictly separate from the guest chat.
     * **Field Worker Notes & Resolution Details:** Live notes submitted from the apartment (e.g., *"Boiler pressure valve replaced; testing hot water"* or *"Waiting for part until Monday 08:00"*), parts replaced/ordered, and actual cost (EUR).
     * **Blocker Escalation:** If a field worker marks a job `blocked`, the tab highlights the blocker immediately and FastAPI transitions the case back to `analyzing_agents` so the `OrchestratorAgent` generates fresh Top-3 recovery options before surfacing it in **Tab 1** (`awaiting_landlord_decision`).

3. **Ongoing Guest ↔ Landlord Chat & Closure Gate**
   * Embeds the same two-way Guest ↔ Landlord chat panel so the landlord can continue messaging the guest while the fix is underway (e.g., *"Technician is 10 minutes away"*) and see guest replies (*"Hot water is working again!"*).
   * Once all required field dispatches are marked `fixed` and the guest confirms resolution (Process 5), the case moves out of Tab 2 into **Tab 4 (History & Audit)**.

---

#### Tab 3 — "Auto-Resolved by Agents" (No Landlord Approval Needed · No Field Worker)

This tab shows cases where the AI solved the guest's problem **autonomously**—strictly when `AutonomyConfidenceJudgeAgent` verified **`accuracy_score > 95%` AND `requires_field_worker == false`**—so the landlord can audit quality without noise.

1. **Auto-Resolved Case Feed (polls every 5 s)**
   * Displays cases in `ai_self_service_attempt` (awaiting guest confirmation) and `self_resolved` (guest confirmed fixed): verified Wi-Fi password, valid door code, travel cot location, Sunday shop rules, stale KB corrected.
   * Each row shows: unit, guest name, `accuracy_score` (`> 95%`), autonomous solution sent, and guest confirmation state.

2. **Per-Case: Agent Reasoning Summary ("How It Thought")**
   * Full transparency rendered from `agent_reasoning_traces`:
     * Truth-check sources verified (`knowledge_base`, `units_snapshot`, `emails`).
     * Why `requires_field_worker = false` and how `AutonomyConfidenceJudgeAgent` computed the `> 95%` accuracy score.
     * The exact Gradium voice / chat message sent to the guest.

3. **Automatic Re-Escalation if Guest Still Has a Problem**
   * If the guest replies that the autonomous fix did **not** solve their issue, the case immediately transitions out of Tab 3 into `analyzing_agents` → **Tab 1**, carrying the **full prior conversation history** so the landlord and agents have complete context.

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

### Process 4 · Automated Team Dispatch, Field Execution & Resolution Recording

**Actor:** Dispatched Field Workers (`Property Management`, `CleanCrew` / `Sauber & Co`, `Technicians`, `Central Ops`, `Guest Experience`)  
**Interface:** **Field Worker Mobile App** — a dedicated **React Native (Expo)** app (`frontend/field_app/`). Field workers log in with their `person_id` or team code and see only the jobs assigned to them.

1. **Automated Work Breakdown & Assignment (ClickHouse-Driven)**
   * The backend's `dispatcher.py` service, triggered immediately after the landlord approves an option (or autonomously for pre-emptive dispatches), creates linked **Job/Task records** in `field_dispatches` and routes them to the right team and person.
   * **Assignment is not manual** — the `ResourceReasoningAssignAgent` pre-computed and reasoned over the candidate pool from `people_snapshot` + active `field_dispatches` during Process 2 (weighing `city`, `department`, `shift_availability`, `languages`, `experience_tags`, live workload, and owner-entry rules). The landlord-approved `assigned_people[]` from `case_solutions` are written directly into `field_dispatches.assigned_people[]`.
   * Assignment examples:
     * *Bed bugs in Stadtbahn Studio:* `Property Management AT` (`Katharina Gruber` / `Stefan Huber`) contacts owner `Herbert Lechner`; `Guest Experience` processes hotel/refund for `Chloé Laurent`; `Central Ops` blocks calendar and handles tomorrow's arrival (`Mateusz Wójcik`); `Schädlingsfrei Wien` gets the 2-visit pest treatment job.
     * *Midnight lock battery critical (Lindenhof 11):* `Property Management DE` (`Sophie Wendt`) gets an urgent battery-swap job before `23:30` arrival, or `Marek Nowak` (night phone) receives key-box backup code ready on one click.

2. **Field Worker Mobile App — Job View, Landlord Chat & Status Updates (`frontend/field_app/`)**
   * Each field worker opens the **React Native (Expo)** app (polling every 5 s via TanStack Query) on their phone.
   * They see a **personal job list** filtered by their `person_id` from `field_dispatches.assigned_people[]`, showing: apartment address, issue type, instructions from the solution card, due time, and current status.
   * **Direct Voice & Text Chat with the Landlord (`dispatch_messages` + Gradium):** On any job, the field worker can speak hands-free via **Gradium real-time voice** (STT/TTS) or text back and forth with the landlord (with optional photo attachments via `expo-image-picker`) to give progress updates or explain why a problem cannot be solved on site.
   * As they execute the job, they tap to advance the status through the pipeline (or tap **`Finish & Close Job`** once complete):

     | Status | Meaning |
     |---|---|
     | `assigned` | Job created, worker notified |
     | `en_route` | Worker confirmed they are heading to the building |
     | `in_apartment` | Worker is on site, work in progress |
     | `fixed` | Work completed, resolution notes entered |
     | `blocked` | Worker cannot complete (e.g., part unavailable, access denied) |
     | `parts_ordered` | Partial fix; follow-up visit scheduled |

   * Status updates flow through `PATCH /api/v1/dispatches/{id}/status` → FastAPI state machine → ClickHouse `field_dispatches` table — and are **immediately visible** in the Supervisor/Landlord Dashboard (**Tab 2** for landlord-approved dispatches, **Tab 3** for auto-resolved dispatches) on the next 3–5 s poll.
   * If a worker marks a job `blocked`, the backend automatically transitions the case to `analyzing_agents` so the `OrchestratorAgent` generates fresh Top-3 recovery options before surfacing it in **Tab 1** (`awaiting_landlord_decision`).

3. **Mandatory Structured Resolution Record in the Database**
   * To mark a job `fixed`, the field worker must complete a short structured form in the portal:
     * **Root cause found** (free text)
     * **Work performed** (dropdown + notes)
     * **Parts replaced / ordered** (item + cost + ETA if ordered)
     * **Actual cost (EUR)**
     * **Follow-up needed?** (yes/no + scheduled date)
   * Submitting the form writes the resolution record to `field_dispatches.resolution_notes` and `resolved_by[]` and fires the **Process 5** closure gate.

---

### Process 5 · Closed-Loop Verification, Guest Follow-Up & Knowledge Sync (Enhancement)

Derived directly from `HOW_WE_WORK.md` (*"Only when the fix is confirmed and the guest has been told. A refund alone does not close a case"*):

1. **Two-Step Closure Gate & Multi-Dispatch Rollup**
   * A single approved option may spawn **multiple `field_dispatches`** (e.g., `Sophie Wendt` delivering a 2nd electric heater + `Haustechnik Kowalczyk` repairing the boiler).
   * **Rollup rule:** The parent case moves to `awaiting_guest_confirmation` only when **all required dispatches** for that case reach `fixed` (whereas **any single** dispatch marked `blocked` immediately moves the case to `analyzing_agents` for re-evaluation).
   * The system automatically sends (or queues for one-click send) the resolution update to the guest in their `preferredLanguage` (via voice callback, app notification, or channel message) and asks for confirmation (e.g., *"Heating is restored / New apartment code is ready—can you confirm everything is working?"*).
   * Only when **all fixes are verified AND guest is informed/confirmed** does the case transition to `closed`.
2. **Live Knowledge & Asset Synchronization**
   * When a technician or ops update changes physical apartment reality (e.g., router changed to `FRITZ!Box 5590`, washing machine `out_of_order`, new monthly building door code `8124#`), the system automatically updates `units.equipmentAndAmenities` and flags/updates stale `knowledge` entries—so the Layer 1 Voice & Text AI never repeats outdated instructions to the next guest.
3. **Dynamic Event Re-Evaluation (Reactive State Machine)**
   * If a new event arrives mid-case (modeled in `SITUATIONS.md` under `whatCanStillHappen`—e.g., a part won't arrive until Monday, a guest threatens a review at 15:00, a new Expedia booking creates a double booking, or a smart lock drops to 5%), the background agent crew automatically **re-opens or updates the active case** and generates fresh **Top-3 mitigation options** for the supervisor/landlord dashboard.

---

## 4. Database State Machine & Core Data Model (POC Schema)

To support real-time updates between the Guest Mobile App (Gradium Voice, Video, Pictures & Text), Background Agents, Supervisor/Landlord Dashboard, and Field Worker Mobile App using **ClickHouse** as the unified analytical and operational store (with video/photo binaries stored in **GCS** and linked via `media_urls[]`), every incident flows through a unified state machine:

```mermaid
stateDiagram-v2
    [*] --> intake: Guest submits problem (voice, video, pictures, or text)
    intake --> ai_self_service_attempt: AutonomyConfidenceJudge > 95% accuracy AND no field worker needed
    ai_self_service_attempt --> self_resolved: Guest confirms fixed (persisted in ClickHouse -> Tab 3)
    ai_self_service_attempt --> analyzing_agents: Guest still has problem (escalate with full chat history)
    intake --> analyzing_agents: Accuracy <= 95% OR field worker / move / consent needed
    analyzing_agents --> awaiting_landlord_decision: Top 3 options written to DB (Tab 1)
    awaiting_landlord_decision --> analyzing_agents: Landlord adds context & clicks Re-Analyze
    awaiting_landlord_decision --> dispatched: Supervisor/Landlord selects 1 option (Tab 2)
    dispatched --> in_progress_field: Field worker taps en_route / in_apartment
    in_progress_field --> analyzing_agents: Any dispatch marked blocked (fresh Top-3 recovery)
    in_progress_field --> awaiting_guest_confirmation: All required dispatches fixed in DB
    awaiting_guest_confirmation --> closed: Guest notified & fix confirmed (Tab 4)
    self_resolved --> [*]
    closed --> [*]
```

### Core Tables Written & Read by the Processes

| Table / Entity | Written By | Read By | Key Fields |
|---|---|---|---|
| `people_snapshot` | `people.json` Seed Loader & HR / Ops updates | Resource Reasoning Agent & Dispatcher | `person_id`, `name`, `department`, `city`, `languages[]`, `shift_availability`, `experience_tags[]`, `is_available`, `updated_at` |
| `units_snapshot` | `units.json` Seed Loader & Knowledge Sync | Intake, Context & Relocation Agents | `unit_id`, `property_id`, `city`, `building_part` (`Vorderhaus`/`Hinterhaus`), `owner_budget_limit_eur`, `equipmentAndAmenities`, `smart_lock_state`, `updated_at` |
| `reservations_snapshot` | `reservations.json` Seed Loader & Ops Sync | Context, Relocation & Border Watcher | `reservation_id`, `unit_id`, `guest_name`, `preferredLanguage`, `arrival_date`, `departure_date`, `payment_state`, `status` |
| `knowledge_base` | `knowledge.json` Seed Loader & Knowledge Sync | Truth-Check & Policy Agents | `knowledge_id`, `unit_id`, `topic`, `content`, `is_stale`, `updated_at` |
| `cases` | Intake Agent / Border Detector / Field Teams | All Dashboards & Agents | `case_id`, `unit_id`, `reservation_id`, `impacted_reservation_ids[]` (downstream arrivals affected by calendar blocks), `source_channel`, `urgency`, `status` (incl. `ai_self_service_attempt`, `self_resolved`), `accuracy_score`, `root_cause_type` (`unit`/`building`/`calendar`), `owner_consent_required`, `owner_consent_at`, `selected_option_id`, `closed_at` |
| `guest_interactions` | Guest Mobile App, AI Agent & Landlord Chat | Background Agents, Guest App & Landlord Dashboard | `interaction_id`, `case_id`, `sender_role` (`guest`/`ai_agent`/`landlord`), `input_mode` (`video`/`image`/`voice`/`text`/`fallback_text`), `language`, `raw_or_transcript_native`, `text_en`, `visual_findings`, `extracted_entities`, `media_urls[]` (GCS URLs, nullable), `self_resolved` |
| `case_solutions` (Top 3) | Decision Evaluator & Ranker Agent | Supervisor / Landlord Dashboard | `solution_id`, `case_id`, `trace_id`, `rank` (`1..3`), `score_breakdown`, `title`, `strategy`, `rationale`, `ruled_out_notes`, `estimated_cost_eur`, `eta`, `required_teams`, `assigned_people[]` (`person_id`, `name`, `expertise`, `due_at`), `requires_owner_consent`, `draft_guest_msg`, `is_selected`, `selected_by`, `decision_note`, `selected_at` |
| `agent_reasoning_traces` | Background Agent Crew | Supervisor / Landlord Dashboard & Audit Log | `trace_id`, `case_id`, `trigger_event`, `thinking_summary`, `agent_steps[]` (`agent_name`, `finding`, `rules_applied[]`, `evidence_refs[]`), `ruled_out_options[]`, `created_at` |
| `agent_memory` | `OrchestratorAgent` & FastAPI Decision Hooks | All Background Agents (`google-adk` session state) | `memory_scope` (`case`/`landlord`/`unit`/`guest`), `entity_id`, `memory_key`, `summary_text`, `chosen_options[]`, `rejected_options[]`, `landlord_constraints[]`, `updated_at` |
| `field_dispatches` | Dispatch Engine & Field Teams | Dashboard, Cleaning/Repair Plan | `dispatch_id`, `case_id`, `department`, `assigned_team`, `assigned_people[]`, `scheduled_at`, `status`, `resolution_notes`, `actual_cost_eur`, `resolved_by[]`, `resolved_at` |
| `dispatch_messages` | Field Worker Mobile App & Landlord Tab 2 | Field Worker App, Landlord Tab 2 & Agents | `message_id`, `dispatch_id`, `case_id`, `sender_role` (`field_worker`/`landlord`), `text`, `media_urls[]`, `created_at` |
| `external_signals` | Email Ingestor & Lock Telemetry | Context Agent & Border Detector | `signal_id`, `signal_type` (`email`/`lock_battery`/`calendar_overlap`/`cleaning_repair`), `raw_ref`, `linked_unit_id`, `processed`, `created_case_id` |
| `case_events_log` | FastAPI State Machine & Agents | Landlord Tab 4 Audit & Delta Poll | `event_id`, `case_id`, `actor_type`, `actor_id`, `action`, `trace_id`, `payload`, `event_ts` |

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


---

## 6. Implemented Operational Enhancements

1. **`awaiting_guest_input` State:** Added alongside `awaiting_landlord_decision`. Automatically set when the AI asks a clarifying diagnostic question, when the Landlord approves a `request_info` proposal, or when the Landlord sends a direct chat message to the guest (`POST /api/v1/cases/{id}/messages`). Automatically returns to `analyzing_agents` when the guest replies.
2. **Same-Building Merged Field Visits:** When a new guest request in the same building matches an already-assigned field worker's expertise and arrives before the worker's scheduled visit date, the agent merges both requests onto that worker. The **Field Worker App** renders a highlighted **🏢 MERGED VISIT · SAME BUILDING** card with **two separate request boxes** inside, and **Landlord Tab 2** displays a `🏢 Merged Same-Building Visit` badge.
3. **Proactive SLA Chaser ("Chase the Fix"):**
   - When a Field Worker marks a job `blocked` or `parts_ordered`, the backend automatically posts an SLA Chaser note, reassures the guest, and wakes `arbio-agents` for backup proposals.
   - Landlord Tab 2 highlights stalled (`assigned` > 15 min) or blocked jobs with **`🔔 Ping Worker`** and **`🔄 Escalate & Backup`** (`POST /api/v1/dispatches/{id}/chase`).
4. **Live Operations KPI Bar & Frontend-Only Request Timer:** Landlord Dashboard displays a 4-card KPI strip (`🤖 AI Auto-Resolved (>95%)`, `⚡ Avg Resolution Time`, `🏢 Merged Visits Saved`, `🚨 Open High / Urgent`) plus a pure-frontend 1-second elapsed timer that freezes into green **`Solved in <duration>`** once solved.
5. **Recurring Unit Fault Alerts (`⚠️ Recurring (Nx)`):** Units with `≥ 2` cases/repair history are badged on both the ticket list and case header.
6. **One-Tap Guest Confirmation & Clean Closure Everywhere:**
   - Guest App displays a **`✅ Yes, it's fixed! / ❌ Still not fixed`** banner on `awaiting_guest_confirmation` and `ai_self_service_attempt`.
   - Landlord Dashboard provides **`✓ Close as Solved`** (`POST /api/v1/cases/{id}/close`) across Tabs 1–3.
   - Closed issues disappear from the Guest App, Field Worker App, and Landlord Tabs 1–3, remaining archived exclusively in **Tab 4 (`History & Audit`)**.
