# Arbio · Functional & Non-Functional Requirements (`REQUIREMENTS.md`)

This document defines the **Functional Requirements (FR)** and **Non-Functional Requirements (NFR)** for the Arbio POC Web Application, aligned with [PROCESSES.md](file:///Volumes/hack/projects/arbio-hack-hunger/docs/project/PROCESSES.md) and [ARCHITECTURE.md](file:///Volumes/hack/projects/arbio-hack-hunger/docs/project/ARCHITECTURE.md).

---

## 1. System Scope & Actors

| Actor | Interface | Primary Responsibility |
|---|---|---|
| **Guest** | **Guest Mobile App** (`frontend/guest_app/` — React Native Expo + **Gradium Voice**) | Communicate via **Gradium real-time voice**, send **video (`expo-camera`)**, **pictures (`expo-image-picker`)**, or **text**; chat with AI/landlord and confirm fixes. |
| **Supervisor / Landlord** | Ops & Landlord Web Dashboard (`frontend/web_app/` — React Web + **Gradium Voice**, 4 Tabs) | Review incoming issues, communicate with guests via **Gradium voice & chat**, evaluate AI Top-3 proposals & iterate with Re-Analyze (Tab 1); track active decisions, live field updates & **communicate with field workers via Gradium voice & chat** (Tab 2); audit auto-resolved cases (Tab 3); inspect closed-case history (Tab 4). |
| **Field Worker** *(Cleaners, Technicians, Property Managers)* | Field Worker Mobile App (`frontend/field_app/` — React Native Expo + **Gradium Voice**) | View assigned jobs, **communicate with the landlord via Gradium voice & chat** (updates/blockers/photos), update live execution status (`assigned → en_route → in_apartment → fixed / blocked`), and finish/close jobs with structured resolution records. |
| **Multi-Agent Crew** | Background Workers (`agents/` — GCP Cloud Run) | Triage intake, truth-check knowledge, gather cross-stay/email/lock context, auto-assign people from ClickHouse, synthesize Top-3 solutions, and detect border cases. |
| **Backend & Warehouse** | FastAPI (`backend/`) + ClickHouse (`db/`) | Enforce state transitions, serve delta-poll endpoints, and persist operational + immutable audit data. |

---

## 2. Functional Requirements (FR)

### FR-1 · Guest Video, Picture, Voice & Text Intake and Autonomous Resolution
* **FR-1.1 Session & Context Binding:** The Guest Mobile App shall authenticate the guest via reservation ID or unit booking link and load `preferredLanguage` (`en`, `de`, `fr`, `it`, `es`), active `reservation`, `unit` profile, and `smart_locks` state.
* **FR-1.2 Multimodal Input with Native Video/Picture Analysis & Fallback:**
  * The guest shall be able to record and send a short **video clip** (`expo-camera`), **take or upload pictures** from camera/gallery (`expo-image-picker`), record **voice** (`expo-av`), or type **text**.
  * Uploaded media shall stream through FastAPI (`POST /api/v1/intake/media`) to **Google Cloud Storage (GCS)** with only `media_urls[]` stored in ClickHouse; **Gemini 2.5 Flash** shall analyze video, pictures, and audio natively (visual evidence + speech transcription in one call).
  * If camera/mic permissions are denied or bandwidth is low, the app shall fall back cleanly to text input (`fallback_text`) without losing conversation state.
* **FR-1.3 Truth-Checked Autonomous Gate:** Before sending an autonomous self-service reply, the Intake Agent shall validate `knowledge` entries against live `units.equipmentAndAmenities`, `cleaning_and_repairs`, and unread `emails` so stale instructions are never sent.
* **FR-1.4 Strict Autonomous Reply & Escalation Gate (`AutonomyConfidenceJudgeAgent`: `> 95%` Accuracy + No Field Worker):** An independent **`AutonomyConfidenceJudgeAgent`** shall evaluate every candidate self-service answer to compute `accuracy_score` (`0–100%`) and `requires_field_worker` (`true/false`). The AI shall autonomously send a solution directly to the guest in `preferredLanguage` (Gradium TTS + chat, `ai_self_service_attempt`) **if and only if** `accuracy_score > 95%` **and** `requires_field_worker == false`. If the guest confirms, the system shall persist the `self_resolved` case in ClickHouse (`cases` with `accuracy_score` & `closed_at`, `guest_interactions`, `agent_reasoning_traces`, `agent_memory`, and `case_events_log`) so the landlord can review everything solved autonomously in **Tab 3**. If the guest replies that they **still have the problem** (or if `accuracy_score <= 95%` or `requires_field_worker == true`), the case shall immediately escalate to `analyzing_agents` → **Landlord Tab 1** with the **complete prior conversation history** attached.
* **FR-1.5 Escalation Without Repetition:** For physical, policy, relocation, refund, or uncertain issues, the system shall provide immediate safe containment tips, set honest response expectations, and persist an `intake` case in ClickHouse without forcing the guest to repeat details.

### FR-2 · Background Multi-Agent Reasoning, Auto-Assignment & Top-3 Synthesis
* **FR-2.1 Parallel Context Aggregation:** The Context & Cross-Stay Memory Agent shall join the live guest thread, full unit equipment status, smart-lock telemetry, unlinked ops `emails`, and prior stays on the same unit (to detect recurring/precursor patterns).
* **FR-2.2 SOP, Ownership & Policy Evaluation:** The SOP & Policy Agent shall classify fault ownership (`unit` vs. building `Hausverwaltung` vs. `calendar`), assign urgency SLAs (`Urgent`, `High`, `Medium`, `Low`), check owner budget/consent gates, and apply relocation priority rules.
* **FR-2.3 Grounded ClickHouse People Reasoning & Tavily External Specialist Fallback:** The `ResourceReasoningAssignAgent` shall query `people_snapshot` joined with `field_dispatches` in ClickHouse and reason over skills, workload, language, and owner-entry rules. If **no internal or contracted partner** is available/qualified to fix the issue, the agent shall use **`tavily-python`** to search online for qualified local specialists, evaluate and rank them (trade match, 24h availability, proximity, credibility), tag them as `source = "external_web_tavily"`, and pass them into `ProposalRankerAgent` to be scored and integrated into the Top-3 recommendations (`person_id`, `name`, `role`, `source`, `expertise`, `due_at`, `contact_ref`).
* **FR-2.4 Top-3 Solution Synthesis & High-to-Low Ranking Algorithm:** The `ProposalRankerAgent` shall generate, filter, score (`0–100`), and **strictly rank Top-3 distinct solutions from highest to lowest score** (`rank 1 > rank 2 > rank 3`, including optional **"Ask Guest / Request More Info"** actions) using the weighted multi-criteria formula (`Safety`, `Speed/SLA`, `Policy`, `Cost`, `Review Risk` with safety-cue weight boost, `-5` Tavily uncontracted-vendor penalty, and `[-5, +5]` `agent_memory` landlord affinity) plus deterministic safety-first tie-breaking and strategy diversity. Each option shall include `score_breakdown`, strategy rationale, estimated cost (EUR), ETA, `assigned_people[]`, `requires_owner_consent`, calendar impact, and pre-drafted guest/owner messages.
* **FR-2.5 Agent Reasoning Traceability:** For every analyzed or auto-resolved case, the crew shall persist an immutable `agent_reasoning_traces` record containing `thinking_summary`, per-agent `agent_steps[]`, cited `evidence_refs[]` (`email_id`, `reservation_id`, `job_id`, `smart_lock_id`, `knowledge_id`), and `ruled_out_options[]`.
* **FR-2.6 Persistent Agent Memory (`agent_memory`):** The `OrchestratorAgent` shall maintain ClickHouse-backed **short-term case memory** (tracking all guest messages, landlord replies, landlord Re-Analyze constraints, previously proposed/rejected options, and the option chosen by the landlord) and **long-term episodic memory** (`landlord`, `unit`, `guest` preferences and chronic patterns) so agents never repeat discarded options or lose conversational context across iterations.
* **FR-2.7 Proactive Border-Case Detection:** The `BorderCaseWatcherAgent` shall continuously scan ClickHouse for low lock batteries (`<= 15%` with tonight arrival), overlapping `paid` reservations, unread building-outage or door-code rotation emails, chronic unit patterns, expiring review promises, and tight turnover collisions, routing every detected signal through **`AutonomyConfidenceJudgeAgent`** (`> 95%` & no field worker → Tab 3; otherwise Stage 2 → Tab 1) and recording all downstream affected bookings in `cases.impacted_reservation_ids[]`.

### FR-3 · Supervisor / Landlord Four-Tab Decision Dashboard
* **FR-3.1 Tab 1 — Live Issues & Agent Proposals:**
  * Shall display real-time incoming cases in `analyzing_agents` and `awaiting_landlord_decision` status, sorted by composite urgency score.
  * Shall stream **live Orchestrator & sub-agent progress messages** via SSE (`GET /api/v1/cases/{id}/progress/stream`, `AgentProgressStepper.tsx`) while `cases.status == 'analyzing_agents'` (initial intake, Re-Analyze iterations, or `blocked` re-evaluations) so the landlord sees what the agents are doing before the Top-3 cards appear.
  * Shall provide a **Two-Way Guest ↔ Landlord Chat Panel** (`guest_interactions` with `sender_role`: `guest` / `ai_agent` / `landlord`) displaying all messages *before*, *during*, and *after* issue creation, allowing the landlord to reply directly to the guest via **Gradium voice or text** (`POST /api/v1/cases/{id}/messages`) with messages appearing in the Guest Mobile App within 2 s.
  * Shall display the Root-Cause Context Card, the **"How the Agents Thought"** reasoning trace panel with clickable evidence citations, and the **3 AI-generated solution cards** side by side (one of which may be an **"Ask Guest / Request More Info"** action).
  * Shall show **automatically pre-assigned people** on each suggested action card—displaying their **name**, **expertise** (when available in `people_snapshot`), and **due time** (`due_at`)—and allow the landlord to override them via a `people_snapshot`-backed dropdown before approving.
  * Shall provide a **Landlord Context Textarea + "Submit Context & Re-Analyze" button** (`POST /api/v1/cases/{id}/reanalyze`) so the landlord can feed additional context/constraints back to the agents and iterate on new Top-3 proposals until a solution is chosen or someone is assigned.
  * Shall provide one-click **"Approve & Dispatch Option X"** (including inline digital owner consent when required), writing an immutable decision audit entry (`actor_id`, `selected_option_id`, `trace_id`, overrides, `decision_note`) and moving the case to **Tab 2**.
* **FR-3.2 Tab 2 — Active Decisions & Field Updates:**
  * Shall display all **current decisions already made** (`dispatched`, `in_progress_field`, `awaiting_guest_confirmation`), showing the approved option, decision maker, timestamp, and dispatched `assigned_people[]`.
  * Shall stream **live updates from the people fixing the issue** (`assigned → en_route → in_apartment → fixed / parts_ordered / blocked`), timestamps, ETA, resolution notes, parts ordered, and actual cost.
  * Shall display ongoing guest messages arriving post-dispatch.
  * If a field worker marks a job `blocked`, Tab 2 shall highlight the blocker and the case shall re-surface in **Tab 1** for a new decision.
* **FR-3.3 Tab 3 — Auto-Resolved by Agents:**
  * Shall display pure AI self-service cases (`ai_self_service_attempt` / `self_resolved`) persisted in ClickHouse and approved by `AutonomyConfidenceJudgeAgent` where **`accuracy_score > 95%` and `requires_field_worker == false`**, showing the accuracy score, agent reasoning summary ("How it thought"), cited evidence, message sent to the guest, and automatic escalation to Tab 1 with full history if the guest still reports an issue.
* **FR-3.4 Tab 4 — History & Audit:**
  * Shall provide a searchable archive of `closed` cases with the full `case_events_log` decision timeline, `resolved_by[]` people records, and knowledge-sync updates.

### FR-4 · Field Worker Mobile App (`frontend/field_app/` — React Native Expo)
* **FR-4.1 Worker-Scoped Job View:** Field workers (cleaners, technicians, property managers) shall log in with `person_id` or team code and see only jobs in `field_dispatches` where they appear in `assigned_people[]`.
* **FR-4.2 Private Field Worker ↔ Landlord Chat:** Workers shall be able to chat directly with the landlord (`POST /api/v1/dispatches/{id}/messages` → `dispatch_messages`, with optional photo attachment via `expo-image-picker`) to report progress or explain why a problem cannot be solved on site—strictly isolated from guest-visible `guest_interactions`.
* **FR-4.3 Real-Time Status Tap-Flow & Job Closure:** Workers shall advance job status (`assigned → en_route → in_apartment → fixed / parts_ordered / blocked`) via `PATCH /api/v1/dispatches/{id}/status`, immediately reflecting in Landlord Tab 2 (or Tab 3 for auto-resolved dispatches). Marking a job `fixed` (**Finish & Close Job**) shall require root cause found, work performed, parts replaced/ordered, actual cost (EUR), and follow-up dependency flag.

### FR-5 · State Machine, Two-Step Closure & Knowledge Sync
* **FR-5.1 Centralized State Guard:** All state mutations shall pass through FastAPI (`backend/services/state_machine.py`); UIs shall never write directly to ClickHouse.
* **FR-5.2 Two-Step Closure Gate & Multi-Dispatch Rollup:** A single approved option may spawn multiple `field_dispatches`. The parent case shall transition to `awaiting_guest_confirmation` (not `closed`) only when **all required dispatches** reach `fixed`, while **any single** `blocked` dispatch shall immediately trigger `analyzing_agents`. The case shall transition to `closed` only after the guest is notified in their `preferredLanguage` and confirms resolution.
* **FR-5.3 Live Knowledge & Asset Sync:** When a fix changes apartment reality (e.g., new router model, repaired appliance, rotated door code), the backend shall update `units_snapshot` and flag/update stale `knowledge` entries.
* **FR-5.4 Reactive Mid-Case Re-Evaluation:** New events arriving mid-case (part delay, `blocked` dispatch, new booking overlap) shall re-trigger the agent crew to generate updated Top-3 mitigation options.

---

## 3. Non-Functional Requirements (NFR)

### NFR-1 · Performance & Near-Real-Time Polling
* **NFR-1.1 End-to-End Latency:** From guest voice, video, photo, or text submission to new case + Top-3 proposals appearing on Landlord Tab 1 shall complete within **4–11 seconds** under normal load (including GCS upload, Gradium voice STT, and Gemini 2.5 Flash native video/picture analysis).
* **NFR-1.2 Tiered Polling Cadence:**
  * Guest Mobile App (`frontend/guest_app/`): **2.0 s** (active) / **10.0 s** (idle) via TanStack Query (`refetchInterval`).
  * Landlord Tab 1 & Tab 2: **3.0 s** via TanStack Query (`refetchInterval: 3000`).
  * Landlord Tab 3 & Field Worker Mobile App (`frontend/field_app/`): **5.0 s** via TanStack Query (`refetchInterval: 5000`).
  * GCP Intake Worker: **2.0 s** (exponential backoff up to `8.0 s` when idle); Border-Case Watcher: **15.0 s**.
* **NFR-1.3 Delta-Poll Efficiency:** ClickHouse `FINAL`/`argMax` delta queries shall target **< 10 ms** (`WHERE updated_at > :since`). *(Production Hardening)* Add a 1-second FastAPI in-memory micro-cache on `max(updated_at)` returning `{"changed": false}` (~60 bytes) when no rows changed.
* **NFR-1.4 Lightweight Payloads:** Video, audio, and photo binaries shall be stored in **GCS** and fetched on-demand via `media_urls[]`—never stored in ClickHouse or embedded in recurring delta-poll payloads.

### NFR-2 · Reliability, Concurrency & UX Stability
* **NFR-2.1 Zero Form Loss on Refresh:** Background polling via TanStack Query (React Web & React Native) shall update only changed list/chat/status components and preserve chat inputs, Re-Analyze textareas, dropdown selections, and scroll position.
* **NFR-2.2 Idempotent Worker Claiming *(Production Hardening)*:** When scaling beyond 1 Cloud Run replica, agent workers shall add `±10%` polling jitter and perform optimistic claim updates (`status = 'analyzing_agents'` with `worker_id`) so two workers never process the same case twice.
* **NFR-2.3 Graceful Degradation:** Failure of **Gradium** STT/TTS, microphone, or camera hardware shall never block issue reporting; text chat fallback shall remain operational at all times.

### NFR-3 · Auditability & Data Integrity
* **NFR-3.1 Immutable Audit Trail:** `guest_interactions`, `dispatch_messages`, `agent_reasoning_traces`, and `case_events_log` shall use append-only ClickHouse `MergeTree` engines so historical conversations, AI reasoning, and landlord approvals cannot be overwritten.
* **NFR-3.2 Versioned Operational State:** Mutable operational tables (`cases`, `case_solutions`, `field_dispatches`, `agent_memory`, `units_snapshot`, `reservations_snapshot`, `people_snapshot`, `knowledge_base`, `external_signals`) shall use `ReplacingMergeTree(updated_at)` queried via `FINAL` or `argMax`.

### NFR-4 · Security & Access Control
* **NFR-4.1 Single Write Gateway:** Only FastAPI and the authenticated GCP Agent Worker may write to ClickHouse; all queries shall be parameterized via `clickhouse-connect`.
* **NFR-4.2 Role-Scoped Data Exposure:** Guests shall only access their own reservation/session; field workers shall only view dispatches assigned to their `person_id`/team; sensitive door codes and guest PII shall not be exposed across unauthorized sessions.
* **NFR-4.3 Automated Code & Deployment Security Auditing (Aikido):** All commits, pull requests, Python dependencies, Dockerfiles, container images, and GCP Cloud Run deployments shall be audited with **Aikido Security** (SAST, SCA, secret scanning, container & cloud posture checks) with critical findings blocking production deploys.

### NFR-5 · Scalability & Deployment
* **NFR-5.1 Independent Cloud Run Deployment:** The `agents/` directory shall remain decoupled from `frontend/` and `backend/` with its own `Dockerfile` and `cloudbuild.yaml` for GCP Cloud Run (`min-instances=1`, `--no-cpu-throttling`).
* **NFR-5.2 Local Reproducibility:** The core backend/web stack (ClickHouse + FastAPI + React Landlord Web Dashboard) shall be runnable locally via `docker-compose.yml`, seeded from `data/*.json` via `db/seed_from_data.py`, with both React Native Expo mobile apps (`frontend/guest_app/` and `frontend/field_app/`) runnable via `npx expo start` (Expo Go).

### NFR-6 · Usability & Localization
* **NFR-6.1 Multilingual Support:** Guest intake and outbound resolution messages shall support at least `en`, `de`, `fr`, `it`, and `es`, while resource matching shall account for worker languages (`de`, `en`, `pl`, `hr`, `it`, `fr`, `es`, `tr`).
* **NFR-6.2 Mobile-Friendly Field UX:** The React Native **Field Worker Mobile App** (`frontend/field_app/`) shall operate smoothly over variable apartment/basement connectivity with minimal payload sizes.


---

## 4. Implemented Hackathon Extensions (Verified)

- **FR-6 · Same-Building Dispatch Merge:** Automatically evaluate `property_id`, scheduled visit date `>` new request creation date, and expertise match; merge requests onto the assigned field worker and display them in a two-box **Same Building** layout in `frontend/field_app/`.
- **FR-7 · Proactive SLA Chaser & Recurring Unit Faults:** Auto-escalate `blocked`/`parts_ordered` dispatches, expose 1-click **`🔔 Ping Worker`** & **`🔄 Escalate & Backup`** in Landlord Tab 2, and flag units with `≥ 2` historical/open issues (`⚠️ Recurring`).
- **FR-8 · Operations KPI Bar, Live/Frozen Timer, `awaiting_guest_input` & Clean Closure:** Show live KPIs at the top of the Landlord Dashboard, compute live elapsed time purely in the frontend (freezing on solved tickets), support `awaiting_guest_input`, provide **`✓ Close as Solved`** across Tabs 1–3, show Guest one-tap **`✅ Yes, it's fixed! / ❌ Still not fixed`** confirmation, and hide closed issues from Guest, Field Worker, and Landlord Tabs 1–3 (archiving them in Tab 4).
- **FR-9 · Mobile UX & Switchers:** Provide searchable **Guest Simulator Switcher** (`guest_app`) and **Field Worker Switcher** (`field_app`, `GET /api/v1/field/workers`) with matching dark slate/indigo styling, full-screen scrollable layouts, seamless iOS keyboard handling, `XMLHttpRequest` multipart uploads to `gs://bucket_leito`, and iOS `setAudioModeAsync` + `ffmpeg` WAV transcoding for Gradium Voice.
