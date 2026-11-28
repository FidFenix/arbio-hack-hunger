# Arbio · Functional & Non-Functional Requirements (`REQUIREMENTS.md`)

This document defines the **Functional Requirements (FR)** and **Non-Functional Requirements (NFR)** for the Arbio POC Web Application, aligned with [PROCESSES.md](file:///Volumes/hack/projects/arbio-hack-hunger/docs/project/PROCESSES.md) and [ARCHITECTURE.md](file:///Volumes/hack/projects/arbio-hack-hunger/docs/project/ARCHITECTURE.md).

---

## 1. System Scope & Actors

| Actor | Interface | Primary Responsibility |
|---|---|---|
| **Guest** | Guest Portal (`frontend/guest_portal/` — Gradio) | Report issues via voice or text (with optional photo), receive autonomous verified answers, and confirm fixes. |
| **Supervisor / Landlord** | Ops & Landlord Dashboard (`frontend/ops_dashboard/` — Streamlit, 4 Tabs) | Review incoming issues, guest updates, and AI Top-3 proposals (Tab 1); track active decisions and live field updates (Tab 2); audit auto-resolved cases (Tab 3); inspect closed-case history (Tab 4). |
| **Field Worker** *(Cleaners, Technicians, Property Managers)* | Field Worker Portal (`frontend/field_portal/` — Gradio) | View assigned jobs, update live execution status (`assigned → en_route → in_apartment → fixed / blocked`), and submit structured resolution records. |
| **Multi-Agent Crew** | Background Workers (`agents/` — GCP Cloud Run) | Triage intake, truth-check knowledge, gather cross-stay/email/lock context, auto-assign people from ClickHouse, synthesize Top-3 solutions, and detect border cases. |
| **Backend & Warehouse** | FastAPI (`backend/`) + ClickHouse (`db/`) | Enforce state transitions, serve delta-poll endpoints, and persist operational + immutable audit data. |

---

## 2. Functional Requirements (FR)

### FR-1 · Guest Voice & Text Intake and Autonomous Resolution
* **FR-1.1 Session & Context Binding:** The Guest Portal shall authenticate the guest via reservation ID or unit booking link and load `preferredLanguage` (`en`, `de`, `fr`, `it`, `es`), active `reservation`, `unit` profile, and `smart_locks` state.
* **FR-1.2 Multimodal Input with Seamless Fallback:**
  * The guest shall be able to submit issues by **voice** (microphone capture + Speech-to-Text with live transcript preview) or **text** (`gr.Chatbot` / `gr.MultimodalTextbox`).
  * If microphone access is denied, network bandwidth is low, or STT confidence is low, the UI shall fall back to text input (`voice_fallback_text`) without losing conversation state.
  * The guest may optionally attach photos (e.g., mould, bites) during intake submission.
* **FR-1.3 Truth-Checked Autonomous Gate:** Before sending an autonomous self-service reply, the Intake Agent shall validate `knowledge` entries against live `units.equipmentAndAmenities`, `cleaning_and_repairs`, and unread `emails` so stale instructions are never sent.
* **FR-1.4 Autonomous Reply & Confirmation:** For safe self-service issues (verified Wi-Fi password, valid door code, Sunday rules, luggage drop), the system shall reply in the guest's `preferredLanguage` (TTS audio + text card) and log `self_resolved` once confirmed.
* **FR-1.5 Escalation Without Repetition:** For physical, policy, relocation, refund, or uncertain issues, the system shall provide immediate safe containment tips, set honest response expectations, and persist an `intake` case in ClickHouse without forcing the guest to repeat details.

### FR-2 · Background Multi-Agent Reasoning, Auto-Assignment & Top-3 Synthesis
* **FR-2.1 Parallel Context Aggregation:** The Context & Cross-Stay Memory Agent shall join the live guest thread, full unit equipment status, smart-lock telemetry, unlinked ops `emails`, and prior stays on the same unit (to detect recurring/precursor patterns).
* **FR-2.2 SOP, Ownership & Policy Evaluation:** The SOP & Policy Agent shall classify fault ownership (`unit` vs. building `Hausverwaltung` vs. `calendar`), assign urgency SLAs (`Urgent`, `High`, `Medium`, `Low`), check owner budget/consent gates, and apply relocation priority rules.
* **FR-2.3 Grounded ClickHouse People Reasoning & Auto-Assignment:** The Resource Reasoning Agent shall query `people_snapshot` joined with `field_dispatches` in ClickHouse, reason over skills, workload, language, and owner-entry rules, and populate `case_solutions.assigned_people[]` (`person_id`, `name`, `role`, `expertise` when available, `due_at`) automatically for every candidate option.
* **FR-2.4 Top-3 Solution Synthesis:** The Solution Synthesizer Agent shall generate **3 distinct, ranked solutions** per escalated case, each containing strategy rationale, estimated cost (EUR), ETA, `assigned_people[]`, `requires_owner_consent`, calendar impact, and pre-drafted guest/owner messages.
* **FR-2.5 Agent Reasoning Traceability:** For every analyzed or auto-resolved case, the crew shall persist an immutable `agent_reasoning_traces` record containing `thinking_summary`, per-agent `agent_steps[]`, cited `evidence_refs[]` (`email_id`, `reservation_id`, `job_id`, `smart_lock_id`, `knowledge_id`), and `ruled_out_options[]`.
* **FR-2.6 Proactive Border-Case Detection:** The Border-Case Watcher shall continuously scan ClickHouse for low lock batteries (`<= 15%` with tonight arrival), overlapping `paid` reservations, unread building-outage or door-code rotation emails, chronic unit patterns, expiring review promises, and tight turnover collisions, opening cases proactively before guests complain.

### FR-3 · Supervisor / Landlord Four-Tab Decision Dashboard
* **FR-3.1 Tab 1 — Live Issues & Agent Proposals:**
  * Shall display real-time incoming cases in `awaiting_landlord_decision` status, sorted by composite urgency score.
  * Shall display a **Live Guest Update Feed** showing all `guest_interactions` for the selected `case_id` (*before*, *during*, and *after* issue creation), updating automatically with a non-intrusive toast on new messages.
  * Shall display the Root-Cause Context Card, the **"How the Agents Thought"** reasoning trace panel with clickable evidence citations, and the **3 AI-generated solution cards** side by side.
  * Shall show **automatically pre-assigned people** on each suggested action card—displaying their **name**, **expertise** (when available in `people_snapshot`), and **due time** (`due_at`)—and allow the landlord to override them via a `people_snapshot`-backed dropdown before approving.
  * Shall provide one-click **"Approve & Dispatch Option X"** (including inline digital owner consent when required), writing an immutable decision audit entry (`actor_id`, `selected_option_id`, `trace_id`, overrides, `decision_note`) and moving the case to **Tab 2**.
* **FR-3.2 Tab 2 — Active Decisions & Field Updates:**
  * Shall display all **current decisions already made** (`dispatched`, `in_progress_field`, `awaiting_guest_confirmation`), showing the approved option, decision maker, timestamp, and dispatched `assigned_people[]`.
  * Shall stream **live updates from the people fixing the issue** (`assigned → en_route → in_apartment → fixed / parts_ordered / blocked`), timestamps, ETA, resolution notes, parts ordered, and actual cost.
  * Shall display ongoing guest messages arriving post-dispatch.
  * If a field worker marks a job `blocked`, Tab 2 shall highlight the blocker and the case shall re-surface in **Tab 1** for a new decision.
* **FR-3.3 Tab 3 — Auto-Resolved by Agents:**
  * Shall display cases resolved autonomously without landlord approval (`self_resolved` or pre-emptive dispatches).
  * Shall show the agent reasoning summary ("How it thought"), policy rule permitting autonomous action, cited evidence, message sent to guest, and live team execution status if a physical job was dispatched.
* **FR-3.4 Tab 4 — History & Audit:**
  * Shall provide a searchable archive of `closed` cases with the full `case_events_log` decision timeline, `resolved_by[]` people records, and knowledge-sync updates.

### FR-4 · Field Worker Portal
* **FR-4.1 Worker-Scoped Job View:** Field workers (cleaners, technicians, property managers) shall log in with `person_id` or team code and see only jobs in `field_dispatches` where they appear in `assigned_people[]`.
* **FR-4.2 Real-Time Status Tap-Flow:** Workers shall advance job status (`assigned → en_route → in_apartment → fixed / parts_ordered / blocked`) via `PATCH /api/v1/dispatches/{id}/status`, immediately reflecting in Landlord Tab 2 (or Tab 3 for auto-resolved dispatches).
* **FR-4.3 Mandatory Structured Resolution Record:** Marking a job `fixed` shall require root cause found, work performed, parts replaced/ordered, actual cost (EUR), and follow-up dependency flag.

### FR-5 · State Machine, Two-Step Closure & Knowledge Sync
* **FR-5.1 Centralized State Guard:** All state mutations shall pass through FastAPI (`backend/services/state_machine.py`); UIs shall never write directly to ClickHouse.
* **FR-5.2 Two-Step Closure Gate:** A `fixed` field dispatch shall transition the case to `awaiting_guest_confirmation` (not `closed`). The case shall transition to `closed` only after the guest is notified in their `preferredLanguage` and confirms resolution.
* **FR-5.3 Live Knowledge & Asset Sync:** When a fix changes apartment reality (e.g., new router model, repaired appliance, rotated door code), the backend shall update `units_snapshot` and flag/update stale `knowledge` entries.
* **FR-5.4 Reactive Mid-Case Re-Evaluation:** New events arriving mid-case (part delay, `blocked` dispatch, new booking overlap) shall re-trigger the agent crew to generate updated Top-3 mitigation options.

---

## 3. Non-Functional Requirements (NFR)

### NFR-1 · Performance & Near-Real-Time Polling
* **NFR-1.1 End-to-End Latency:** From guest voice/text submission to new case + Top-3 proposals appearing on Landlord Tab 1 shall complete within **3–9 seconds** under normal load.
* **NFR-1.2 Tiered Polling Cadence:**
  * Guest Portal: **2.0 s** (active) / **10.0 s** (idle) via `gr.Timer`.
  * Landlord Tab 1 & Tab 2: **3.0 s** via `@st.fragment(run_every="3s")`.
  * Landlord Tab 3 & Field Worker Portal: **5.0 s** (`@st.fragment` / `gr.Timer`).
  * GCP Intake Worker: **2.0 s** (exponential backoff up to `8.0 s` when idle); Border-Case Watcher: **15.0 s**.
* **NFR-1.3 Delta-Poll Efficiency:** Poll endpoints shall check a 1-second FastAPI in-memory micro-cache on `max(updated_at)` and return `{"changed": false}` (~60 bytes) when no rows changed. ClickHouse `FINAL`/`argMax` delta queries shall target **< 10 ms**.
* **NFR-1.4 Lightweight Payloads:** Binary photo attachments shall only be uploaded on intake and fetched on-demand when viewing a case—never included in recurring delta-poll payloads.

### NFR-2 · Reliability, Concurrency & UX Stability
* **NFR-2.1 Zero Form Loss on Refresh:** Background polling in Streamlit (`@st.fragment`) and Gradio (`gr.Timer`) shall update only changed list/feed containers and preserve `st.session_state` form inputs, dropdown selections, and scroll position.
* **NFR-2.2 Idempotent Worker Claiming:** Cloud Run agent replicas shall add `±10%` polling jitter and perform optimistic claim updates (`status = 'analyzing_agents'` with `worker_id`) so two workers never process the same case twice.
* **NFR-2.3 Graceful Degradation:** Failure of STT or microphone hardware shall never block issue reporting; text chat fallback shall remain operational at all times.

### NFR-3 · Auditability & Data Integrity
* **NFR-3.1 Immutable Audit Trail:** `guest_interactions`, `agent_reasoning_traces`, and `case_events_log` shall use append-only ClickHouse `MergeTree` engines so historical transcripts, AI reasoning, and landlord approvals cannot be overwritten.
* **NFR-3.2 Versioned Operational State:** Mutable operational tables (`cases`, `case_solutions`, `field_dispatches`, `units_snapshot`, `people_snapshot`) shall use `ReplacingMergeTree(updated_at)` queried via `FINAL` or `argMax`.

### NFR-4 · Security & Access Control
* **NFR-4.1 Single Write Gateway:** Only FastAPI and the authenticated GCP Agent Worker may write to ClickHouse; all queries shall be parameterized via `clickhouse-connect`.
* **NFR-4.2 Role-Scoped Data Exposure:** Guests shall only access their own reservation/session; field workers shall only view dispatches assigned to their `person_id`/team; sensitive door codes and guest PII shall not be exposed across unauthorized sessions.

### NFR-5 · Scalability & Deployment
* **NFR-5.1 Independent Cloud Run Deployment:** The `agents/` directory shall remain decoupled from `frontend/` and `backend/` with its own `Dockerfile` and `cloudbuild.yaml` for GCP Cloud Run (`min-instances=1`, `--no-cpu-throttling`).
* **NFR-5.2 Local Reproducibility:** The full stack (ClickHouse + FastAPI + Gradio Portals + Streamlit Dashboard) shall be runnable locally via `docker-compose.yml` and seedable from `data/*.json` via `db/seed_from_data.py`.

### NFR-6 · Usability & Localization
* **NFR-6.1 Multilingual Support:** Guest intake and outbound resolution messages shall support at least `en`, `de`, `fr`, `it`, and `es`, while resource matching shall account for worker languages (`de`, `en`, `pl`, `hr`, `it`, `fr`, `es`, `tr`).
* **NFR-6.2 Mobile-Friendly Field UX:** The Field Worker Portal shall be usable on mobile browsers over variable apartment/basement connectivity with minimal payload sizes.
