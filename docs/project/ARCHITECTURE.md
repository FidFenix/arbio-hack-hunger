# Arbio · System Architecture & Project Structure

This document defines the Python-first technical architecture, directory layout, **ClickHouse** data layer, **Gradio** voice/text interface, **GCP-ready `agents/`** deployment module, and the **polling / refresh strategy** that powers near-real-time updates across the Guest Portal, Supervisor/Landlord Dashboard, and Field Dispatch views.

---

## 1. High-Level Architecture

```mermaid
flowchart TB
    subgraph ClientLayer["Python Frontend Layer"]
        G["Guest Portal (Gradio)<br/>Voice Mic STT/TTS + Text Fallback + Photos<br/>Polls case updates every 2s via gr.Timer"]
        D["Supervisor / Landlord Dashboard (Streamlit)<br/>Tab 1: Live Issues + Top-3 Proposals + Guest Feed<br/>Tab 2: Active Decisions + Field Worker Updates<br/>Tab 3: Auto-Resolved + Agent Thoughts + Team Status<br/>Tab 4: History and Audit<br/>Polls delta state every 3s via st.fragment run_every=3"]
        FW["Field Worker Portal (Gradio)<br/>Assigned jobs list + Status update tap-flow<br/>Polls new assignments every 5s via gr.Timer"]
    end

    subgraph BackendLayer["Python Backend Layer (FastAPI)"]
        API["FastAPI Service (backend/)<br/>Auth/Session, Intake Endpoints, Decision API,<br/>Dispatch Router, Field Status PATCH,<br/>Delta-Poll Endpoints (/poll/*)"]
    end

    subgraph AgentLayer["GCP Agents Layer (agents/ · Cloud Run)"]
        Worker["Agent Orchestrator Worker<br/>Polls intake and open events every 2s"]
        Watcher["Proactive Border-Case Watcher<br/>Scans telemetry, emails and calendar every 15s"]
        Crew["Multi-Agent Crew<br/>1. Intake and Truth-Check Agent<br/>2. Context and Cross-Stay Memory Agent<br/>3. SOP, Policy and Resource Agent<br/>   auto-assigns from people_snapshot<br/>4. Top-3 Solution Synthesizer"]
        Worker --> Crew
        Watcher --> Crew
    end

    subgraph DataLayer["ClickHouse Database"]
        CH[("ClickHouse Cluster / Cloud<br/>Append-Only Events + ReplacingMergeTree<br/>Sub-10ms Versioned Delta Queries")]
    end

    G <-->|"REST + Audio/Text (2s status poll)"| API
    D <-->|"GET /api/v1/poll/dashboard?since=ts (3s delta poll)"| API
    FW <-->|"GET /api/v1/field/jobs?person_id=X (5s poll) + PATCH /dispatches/{id}/status"| API
    API <-->|"clickhouse-connect Parameterized queries"| CH
    Worker <-->|"Polls pending cases Writes Top-3 solutions + reasoning traces"| CH
    Watcher <-->|"Scans locks, emails, overlaps, turnarounds"| CH
```

---

## 2. Core Technology Stack & Python Libraries

| Layer | Technology & Key Python Libraries | Role |
|---|---|---|
| **Guest Voice & Text UI** | **Gradio** (`gradio`, `httpx`) | Multilingual voice recording (`gr.Audio`), Speech-to-Text / Text-to-Speech, always-available text chat fallback (`gr.Chatbot` + `gr.MultimodalTextbox`), photo attachments, and `gr.Timer` status polling |
| **Supervisor / Landlord Dashboard** | **Streamlit** (`streamlit`, `httpx`, `pandas`) | Four-tab real-time Operations & Decision Dashboard: **Tab 1** Live issues + AI Top-3 proposals + guest feed (3s poll); **Tab 2** Active decisions already made + live field worker updates (3s poll); **Tab 3** Auto-resolved cases + agent thoughts + team status (5s poll); **Tab 4** History & audit. Uses `st.fragment(run_every=...)` for flicker-free partial refreshes. |
| **Field Worker Portal** | **Gradio** (`gradio`, `httpx`) | Lightweight mobile-friendly portal for cleaners, technicians, and property managers. Shows personal job list from `field_dispatches.assigned_people[]`, tap-to-advance status pipeline (`assigned → en_route → in_apartment → fixed/blocked`), and resolution note form. `gr.Timer(5.0)` polls for new assignments. |
| **Backend API & State Machine** | **FastAPI** (`fastapi`, `uvicorn[standard]`, `pydantic>=2`, `pydantic-settings`) | Enforces case state transitions, serves REST & delta-poll endpoints, handles audio/text intake, dispatches teams, and syncs knowledge updates |
| **Agent Runtime & Low-Effort GCP Deploy** | **`google-adk` + `google-genai`** + `tenacity`, `pydantic>=2`, `pydantic-settings`, `google-cloud-logging`, `httpx` | **Zero-boilerplate GCP agent stack:** `google-adk` (Agent Development Kit) orchestrates the multi-agent crew and ships a built-in `adk deploy cloud_run` CLI; `google-genai` calls Gemini 2.5 Flash/Pro on Vertex AI (via ADC/IAM, no key rotation) with native Pydantic `response_schema` for guaranteed JSON Top-3 outputs; `tenacity` handles LLM/DB retries; `google-cloud-logging` streams structured traces straight to Cloud Logging. |
| **Voice (STT / TTS)** | `google-cloud-speech` + `google-cloud-texttospeech` *(or `faster-whisper` + `edge-tts` locally)* | Multilingual Speech-to-Text and Text-to-Speech behind `agents/voice/speech.py` |
| **Database** | **ClickHouse** (`clickhouse-connect`) | High-speed analytical + operational event store (`MergeTree` / `ReplacingMergeTree`) storing seeded PMS data, guest interactions, Top-3 solutions, reasoning traces, dispatches, and audit logs |

---

## 3. Project Directory Structure

```text
arbio-hack-hunger/
├── data/                              # Provided hackathon snapshot JSONs (read-only seed source)
├── docs/
│   ├── data/                          # Challenge documentation (README, HOW_WE_WORK, SITUATIONS)
│   └── project/
│       ├── PROCESSES.md               # End-to-end functional workflows & state machine
│       ├── ARCHITECTURE.md            # This document
│       └── DEPLOYMENT.md              # Local & GCP deployment guide
├── notebook/                          # EDA & clustering notebooks (main.ipynb, conversations.ipynb)
│
├── agents/                            # [GCP-DEPLOYABLE] Autonomous & background multi-agent package
│   ├── Dockerfile                     # Standalone container for Cloud Run worker / job
│   ├── cloudbuild.yaml                # GCP Cloud Build -> Artifact Registry -> Cloud Run deploy
│   ├── pyproject.toml / requirements.txt
│   ├── config.py                      # Env vars: CLICKHOUSE_*, LLM_API_KEY, POLL_INTERVALS
│   ├── main.py                        # Entrypoint: runs async orchestrator + border-case watcher loops
│   ├── tools/
│   │   ├── clickhouse_tools.py        # Read/write tools (unit, reservations, emails, locks, memory)
│   │   ├── truth_checker.py           # Cross-checks KB vs. equipment status, repairs & unread emails
│   │   └── calendar_matcher.py        # Finds available replacement units & staff/technicians
│   ├── crew/
│   │   ├── intake_agent.py            # Multilingual Voice/Text NLU + safe self-service resolver
│   │   ├── context_memory_agent.py    # Reads full thread + cross-stay unit history + emails
│   │   ├── policy_sop_agent.py        # Applies HOW_WE_WORK SLAs, budget limits & owner consent rules
│   │   ├── synthesizer_agent.py       # Ranks and writes best 3 solutions to ClickHouse
│   │   └── border_watcher.py          # Proactive scanner (battery<=15%, overlaps, code changes)
│   └── voice/
│       └── speech.py                  # Multilingual STT & TTS wrappers (with text fallback)
│
├── backend/                           # Python FastAPI service (API gateway + state machine)
│   ├── app.py                         # FastAPI app factory, CORS, lifespan ClickHouse pool
│   ├── config.py                      # Settings & polling cache TTL configuration
│   ├── db/
│   │   ├── client.py                  # Thread-safe clickhouse-connect client & query helpers
│   │   └── queries.py                 # Parameterized delta-poll & state-transition queries
│   ├── models/
│   │   └── schemas.py                 # Pydantic models (Case, SolutionOption, Dispatch, PollDelta)
│   ├── routes/
│   │   ├── guest.py                   # POST /intake/voice, POST /intake/text, GET /guest/poll
│   │   ├── dashboard.py               # GET /poll/dashboard, POST /cases/{id}/select-option
│   │   ├── dispatch.py                # GET /field/jobs, GET /poll/field, PATCH /dispatches/{id}/status
│   │   └── simulator.py               # POST /replay/tick (replays SITUATIONS.md events for demos)
│   └── services/
│       ├── state_machine.py           # Validates allowed transitions & 2-step closure gate
│       └── dispatcher.py              # Resolves best people/teams by city, role, shift & language
│
├── frontend/                          # Python UI layer
│   ├── guest_portal/                  # Gradio Guest Voice & Text Web App
│   │   ├── app.py                     # Gradio Blocks UI (Mic + Text Chat + Photo Upload + gr.Timer)
│   │   └── api_client.py              # Calls FastAPI /intake/* and /guest/poll
│   ├── ops_dashboard/                 # Streamlit Supervisor/Landlord Dashboard (4 tabs)
│   │   ├── app.py                     # Main Streamlit multipage shell & global polling state
│   │   ├── pages/
│   │   │   ├── 1_Live_Issues.py       # Tab 1: Incoming issues + Top-3 proposals + live guest feed
│   │   │   │                          #   • 3s @st.fragment poll on cases + guest_interactions
│   │   │   │                          #   • Pre-assigned people shown per option card (from people_snapshot)
│   │   │   │                          #   • Landlord override dropdown + Approve & Dispatch button
│   │   │   ├── 2_Active_Decisions.py  # Tab 2: Decisions already made + live updates from field workers
│   │   │   │                          #   • 3s @st.fragment poll on dispatched/in-progress cases & field_dispatches
│   │   │   │                          #   • Shows approved option, assigned people, status pipeline & field notes
│   │   │   ├── 3_Auto_Resolved.py     # Tab 3: Agent-resolved cases + reasoning summary + team live status
│   │   │   │                          #   • 5s @st.fragment poll on field_dispatches
│   │   │   │                          #   • "How it thought" panel from agent_reasoning_traces
│   │   │   │                          #   • Status pipeline: assigned → en_route → in_apartment → fixed
│   │   │   └── 4_History_Audit.py     # Tab 4: Closed-case archive, decision audit timeline, KB sync log
│   │   └── components/
│   │       ├── solution_cards.py      # Side-by-side 3-option comparison, pre-assigned people & approval button
│   │       ├── dispatch_tracker.py    # Live field worker status pipeline, ETA & resolution notes feed
│   │       ├── reasoning_trace.py     # "How the Agents Thought" summary, evidence refs & audit log
│   │       ├── guest_feed.py          # Live guest interaction stream (pre/during/post issue, 3s poll)
│   │       └── context_panel.py       # Transcript, unit history, locks, linked ops emails
│   └── field_portal/                  # Gradio Field Worker Portal (cleaners, technicians, property managers)
│       ├── app.py                     # gr.Blocks: personal job list + status update form + gr.Timer(5s)
│       └── api_client.py              # GET /api/v1/field/jobs?person_id=... + PATCH /dispatches/{id}/status
│
├── db/                                # ClickHouse schemas & data loader
│   ├── schema.sql                     # ClickHouse DDL (MergeTree & ReplacingMergeTree tables)
│   └── seed_from_data.py              # Loads data/*.json snapshot into ClickHouse
│
├── tests/                             # Unit & integration tests (state machine, truth check, replay)
├── requirements.txt                   # Shared workspace Python dependencies
└── docker-compose.yml                 # Local dev orchestration (ClickHouse + FastAPI + Gradio + Streamlit)
```

---

## 4. Layer Responsibilities

### 4.1 Frontend Layer (Python)

#### A. Guest Voice & Text Portal (`frontend/guest_portal/app.py` — **Gradio**)
* **Why Gradio:** Native browser microphone capture (`gr.Audio(sources=["microphone"], type="filepath")`), built-in `gr.Chatbot` + `gr.MultimodalTextbox` for text/photo fallback, audio playback (`gr.Audio(autoplay=True)`) for TTS replies, and native `gr.Timer` for reactive UI updates without writing JavaScript.
* **Resilient Voice + Text UX:**
  * Guests can hold/click **Record Voice** or immediately type in the **Text Chat** box (and attach photos such as mould or mattress bugs).
  * If mic permission fails, STT fails, or audio confidence is low, Gradio displays a subtle prompt (*"Voice unclear — feel free to type below"*) while preserving the full conversation thread.
* **Polling in Gradio:** Uses `gr.Timer(value=2.0)` bound to `session_id` to fetch agent/landlord updates (e.g., *"Technician Kowalczyk confirmed for 16:00"* or *"We moved you to a warm apartment — new code attached"*) and trigger TTS + chat updates automatically.

#### B. Supervisor / Landlord Dashboard (`frontend/ops_dashboard/` — **Streamlit**, Four Tabs)

The Supervisor/Landlord dashboard is the central command UI for operations managers and apartment owners. It is a Streamlit multipage app with **four distinct tabs**, each refreshed independently using `@st.fragment(run_every=...)` so the landlord's typed notes, scroll position, and open modals are never disrupted by background updates.

**Tab 1 — "Live Issues & Agent Proposals"** (`pages/1_Live_Issues.py`)
* Real-time queue of cases in `awaiting_landlord_decision` status, sorted by urgency score. Polls every **3 s** via `@st.fragment(run_every="3s")`.
* Clicking a row opens the **Case Detail Panel** with:
  * **Live Guest Update Feed** (`components/guest_feed.py`): chronological stream of `guest_interactions` for this `case_id` — messages sent before, during, and after the issue was logged — updated in real time. A non-intrusive toast fires when a new guest message arrives so the landlord is never working from stale context.
  * **Root-Cause Context Card** (`components/context_panel.py`): unit, reservation, smart lock state, maintenance history, matched ops emails.
  * **"How the Agents Thought" Reasoning Panel** (`components/reasoning_trace.py`): transparent, human-readable per-agent finding bullets, clickable evidence citations, ranking rationale, and ruled-out alternatives sourced from `agent_reasoning_traces`.
  * **Three AI-Generated Solution Cards** (`components/solution_cards.py`): side-by-side with cost, ETA, policy badge, and **pre-assigned people pre-filled** (populated by the Resource Availability Agent's `people_snapshot` scoring query — no manual lookup needed). Landlord can override the suggested people via a dropdown before approving.
* **"Approve & Dispatch Option X"** button triggers `POST /api/v1/cases/{id}/select-option`, writing the decision audit entry, moving the case into **Tab 2**, and firing team dispatch.

**Tab 2 — "Active Decisions & Field Updates"** (`pages/2_Active_Decisions.py`)
* Live tracker for **decisions already made** by the supervisor/landlord (`dispatched`, `in_progress_field`, `awaiting_guest_confirmation`). Polls every **3 s** via `@st.fragment(run_every="3s")`.
* Shows the approved option, who decided & when, and the **dispatched people** (`assigned_people[]`).
* **Live Field Worker Updates** (`components/dispatch_tracker.py`): displays real-time status transitions (`assigned → en_route → in_apartment → fixed / parts_ordered / blocked`), timestamps, ETA, resolution notes, parts ordered, and actual cost submitted from the Field Worker Portal.
* Also embeds the **Live Guest Update Feed** (`components/guest_feed.py`) so the landlord sees any new guest messages while the fix is underway. If a worker marks a job `blocked`, it is highlighted here and re-surfaces in Tab 1.

**Tab 3 — "Auto-Resolved by Agents"** (`pages/3_Auto_Resolved.py`)
* Cases resolved autonomously (self-service FAQ, Wi-Fi password, stale knowledge corrected) or pre-emptive dispatches (battery swap before midnight arrival). Polls every **5 s** via `@st.fragment(run_every="5s")`.
* Per case: auto-resolution type, action taken, response sent to guest, and full **agent reasoning summary** ("How it thought") from `agent_reasoning_traces`.
* For physically dispatched autonomous jobs: live **field team execution status** pipeline (`assigned → en_route → in_apartment → fixed`), updated in real time as field workers tap status updates in the Field Worker Portal. If a worker marks `blocked`, the case automatically re-surfaces in Tab 1.

**Tab 4 — "History & Audit"** (`pages/4_History_Audit.py`)
* Searchable archive of all closed cases. Full decision audit timeline per case from `case_events_log`. Who decided, which `trace_id` was reviewed, manual overrides, field resolution record, KB sync events.

* **Flicker-Free Partial Polling:** Each tab's `@st.fragment` wraps only the live data containers; the approval forms, resolution notes, and dropdowns read from `st.session_state` and are never wiped by background updates.

#### C. Field Worker Portal (`frontend/field_portal/` — **Gradio**)

A lightweight, mobile-first Gradio app for the people who physically do the work: **cleaners** (`CleanCrew Berlin`, `Sauber & Co Wien`), **technicians** (`Haustechnik Kowalczyk`, `ElektroBlitz Berlin`, `Installateur Wagner`, `Schädlingsfrei Wien`), and **internal property managers** (`Sophie Wendt`, `Marek Nowak`, `Jonas Albrecht`, `Katharina Gruber`, `Stefan Huber`, etc.).

* **Login:** Field workers authenticate with their `person_id` or team code. The app immediately filters `field_dispatches` by `assigned_people[]` to show only their own jobs — no routing or navigation needed.
* **Job List (polls every 5 s via `gr.Timer(value=5.0)`):** Each job card shows apartment address, issue type, instructions from the solution card, priority, and current status badge.
* **Status Tap-Flow:** One tap per stage — `assigned → en_route → in_apartment → fixed/blocked/parts_ordered`. Each tap fires `PATCH /api/v1/dispatches/{id}/status` through FastAPI, writing to ClickHouse instantly.
  * Status change is **immediately visible** in the Supervisor/Landlord Dashboard (**Tab 2** for landlord-approved decisions, **Tab 3** for auto-resolved dispatches) on the next 3–5 s poll.
  * If status is set to `blocked`, FastAPI state machine auto-transitions the linked `case` back to `awaiting_landlord_decision` and surfaces it in Landlord Tab 1.
* **Resolution Form (on `fixed`):** Short structured form — root cause, work performed, parts replaced/ordered, actual cost (EUR), follow-up visit needed? — required before the job can be marked complete. Submission triggers the Process 5 two-step closure gate.
* **Why Gradio (not Streamlit):** `gr.Timer` provides true reactive push-on-data-change UX without full page reloads, keeping the portal snappy on mobile connections even at 5-second intervals. The form state is preserved by Gradio's block event model.

---

### 4.2 Backend Layer (`backend/` — **FastAPI**)

FastAPI acts as the single write-validation gateway between the UIs and ClickHouse:
* **No direct UI-to-DB writes:** Gradio and Streamlit never mutate ClickHouse directly; all mutations go through FastAPI so Pydantic validation, case state-machine guards, and two-step closure rules (`fix_confirmed AND guest_notified`) are strictly enforced.
* **Lightweight Delta-Poll Endpoints:** Exposes `/api/v1/poll/dashboard?since=<iso_ts>` (Tab 1 & guest feed), `/api/v1/poll/field?status=active_decisions&since=<iso_ts>` (Tab 2 live updates from field workers), `/api/v1/poll/field?status=auto_resolved&since=<iso_ts>` (Tab 3 team status), and `/api/v1/field/jobs?person_id=<id>&since=<iso_ts>` + `PATCH /api/v1/dispatches/{id}/status` (Field Worker Portal), returning an integer `version` / `max_updated_at` plus changed rows only, minimizing payload size on 2–5 second polls.

---

### 4.3 GCP Agents Directory (`agents/` — **Google Cloud Run**)

Keeping `agents/` completely decoupled from `frontend/` and `backend/` allows independent scaling and deployment on GCP:
* **Deployment Target:** **Google Cloud Run (Always-on Worker Service with `min-instances=1`, `--no-cpu-throttling`)** so background loops stay warm for sub-2-second reaction times without cold starts, or triggered via Cloud Pub/Sub + Cloud Scheduler in production.
* **Internal Loops:**
  1. **Intake & Re-evaluation Worker (`2s` poll):** Claims `cases` in status `intake` or `analyzing_agents`, runs Context/Memory → SOP/Policy → **Resource & Auto-Assignment** → Top-3 Synthesizer, and writes both `case_solutions` (`rank 1..3`, each with pre-computed `assigned_people[]` from a `people_snapshot` scoring query ranked by `city_match, shift_availability, experience_match, language_match`) and an immutable `agent_reasoning_traces` summary (`thinking_summary`, per-agent `agent_steps[]`, `evidence_refs[]`, `ruled_out_options[]`) into ClickHouse.
  2. **Proactive Border-Case Watcher (`15s` poll):** Scans `smart_locks` (battery `<= 15%` + tonight arrival), `reservations` (date overlaps), `emails` (unread building notices / door-code changes), and `conversations` (cross-stay precursor keywords), automatically creating `cases` + reasoning trace + Top-3 options before guests complain.
* **Truth-Checking Guardrail:** Before the Intake Agent responds autonomously via voice/text, `truth_checker.py` joins `knowledge` against `units.equipmentAndAmenities`, `cleaning_and_repairs`, and `emails` so outdated KB entries cannot cause bad replies.

---

### 4.4 Database Layer (**ClickHouse**)

ClickHouse is primarily an append-only columnar engine, so the schema uses **append-only event logs (`MergeTree`)** for immutable audit history and **`ReplacingMergeTree(updated_at)`** (queried with `FINAL` or `argMax`) for mutable operational entities (`cases`, `case_solutions`, `field_dispatches`):

| Table | Engine | `ORDER BY` Key | Purpose |
|---|---|---|---|
| `people_snapshot` | `ReplacingMergeTree(updated_at)` | `(person_id)` | Seeded from `people.json`. `person_id`, `name`, `department`, `city`, `languages[]`, `shift_availability`, `experience_tags[]`, `is_available`. Queried by Resource Agent for auto-assignment scoring. |
| `units_snapshot` | `ReplacingMergeTree(updated_at)` | `(unit_id)` | Portfolio hierarchy, equipment status (`operational` / `out_of_order`), lock states |
| `reservations_snapshot` | `ReplacingMergeTree(updated_at)` | `(unit_id, arrival_date, reservation_id)` | Reservations, payment & lifecycle states, double-booking detection |
| `external_signals` | `ReplacingMergeTree(updated_at)` | `(signal_type, received_at, signal_id)` | Unlinked ops emails, smart-lock battery events, situation replay events |
| `cases` | `ReplacingMergeTree(updated_at)` | `(status, urgency_score, updated_at, case_id)` | Core ticket state machine, root cause, owner consent, selected option |
| `guest_interactions` | `MergeTree` | `(case_id, created_at, interaction_id)` | Immutable log of voice transcripts, text fallback messages, TTS replies & attachments |
| `case_solutions` | `ReplacingMergeTree(updated_at)` | `(case_id, rank, solution_id)` | The 3 AI-generated options per case + `trace_id`, rationale, landlord selection & decision note |
| `agent_reasoning_traces` | `MergeTree` | `(case_id, created_at, trace_id)` | Immutable "how the agents thought" summary, per-agent steps, cited evidence IDs & ruled-out options |
| `field_dispatches` | `ReplacingMergeTree(updated_at)` | `(assigned_team, status, updated_at, dispatch_id)` | Building/apartment team assignments, responsible people, and resolution records |
| `case_events_log` | `MergeTree` | `(case_id, event_ts)` | Full immutable audit trail (`actor_type`, `actor_id`, `action`, `trace_id`, `payload`) powering delta polling & decision traceability |

---

## 5. Polling & Refresh Architecture (Near-Real-Time UX)

Because ClickHouse is optimized for fast columnar scans rather than WebSocket push triggers, near-real-time synchronization is achieved via **tiered, delta-based polling** designed to feel instant (`~2–3s` end-to-end) without overloading ClickHouse or causing UI flicker.

### 5.1 Polling Cadence Matrix

| Consumer | Target Endpoint / Query | Interval | Trigger / Mechanism | Why This Interval |
|---|---|---|---|---|
| **Guest Portal (Gradio)** | `GET /api/v1/guest/poll?session_id=...&since=ts` | **2.0 s** (active chat/triage)<br>**10.0 s** (idle/closed) | `gr.Timer` | Feels conversational when waiting for AI or landlord approval while keeping idle tabs cheap |
| **Supervisor / Landlord Tab 1 (Streamlit)** | `GET /api/v1/poll/dashboard?since=ts` | **3.0 s** | `@st.fragment(run_every="3s")` on live-queue + guest feed | New AI Top-3 options and new guest messages appear almost immediately after background agents write to ClickHouse |
| **Supervisor / Landlord Tab 2 (Streamlit)** | `GET /api/v1/poll/field?status=active_decisions&since=ts` | **3.0 s** | `@st.fragment(run_every="3s")` on active dispatches + guest feed | Landlord sees live status updates, ETA, and notes from the people fixing the issue within 3 s |
| **Supervisor / Landlord Tab 3 (Streamlit)** | `GET /api/v1/poll/field?status=auto_resolved&since=ts` | **5.0 s** | `@st.fragment(run_every="5s")` | Field team live status updates on auto-resolved dispatches visible within 5 s of field worker tapping status |
| **Field Worker Portal (Gradio)** | `GET /api/v1/field/jobs?person_id=...&since=ts` | **5.0 s** | `gr.Timer(value=5.0)` | Field workers receive new job assignments within 5 s of landlord approval; battery-friendly on mobile |
| **GCP Agent Intake Worker** | ClickHouse `SELECT ... FROM cases FINAL WHERE status IN ('intake','analyzing_agents')` | **2.0 s** (with exponential backoff up to `8s` when idle) | Async `asyncio` loop in Cloud Run | Picks up escalated voice/text problems within 2 seconds |
| **GCP Border-Case Watcher** | ClickHouse scan across `smart_locks`, `reservations`, `external_signals`, `conversations` | **15.0 s** | Async `asyncio` loop in Cloud Run | Catches battery alerts, double bookings, and unread emails promptly without noisy polling |
| **ClickHouse Seed / Static Cache** | `units`, `people`, `knowledge` metadata | **60.0 s** (or on explicit knowledge-sync event) | `@st.cache_data(ttl=60)` in FastAPI/Streamlit | Static reference tables rarely change; caching avoids redundant DB reads on every 3s poll |

### 5.2 How 2–3 Second Polling Stays Fast & Flicker-Free

1. **Cursor-Based Delta Queries (`since` + `version` check):**
   * Every poll first executes a tiny version check (`SELECT max(updated_at), count() FROM cases FINAL`) cached in FastAPI memory for **1 second** (`micro-cache`) so 10 open dashboard tabs share a single ClickHouse query per second.
   * If `max(updated_at) <= client_since_ts`, the backend returns HTTP `200 {"changed": false}` (~60 bytes), and the frontend **skips re-rendering** completely.
2. **State Preservation During Refresh (Zero Form Loss):**
   * In Streamlit, `@st.fragment(run_every="3s")` wraps **only** the live queue table and status badges. The active **Option Selection / Resolution Form** reads from `st.session_state` and only updates if the specific `case_id` changes state externally (showing a non-intrusive toast: *"New guest message arrived — context updated"* rather than wiping typed notes).
   * In Gradio, `gr.Timer` appends only messages with `created_at > last_msg_ts` to `gr.Chatbot` state.
3. **ClickHouse `ReplacingMergeTree` Optimization for Polls:**
   * Keep the `cases` and `case_solutions` tables sorted by `(updated_at)` or maintain a lightweight `case_latest_state` view using `argMax(..., updated_at) GROUP BY case_id`—ensuring `FINAL` or aggregation scans take `< 5–10 ms` at hackathon and early production scale.
4. **Adaptive Backoff & Jitter:**
   * GCP background workers add `±10%` random jitter to polling intervals to avoid thundering-herd spikes across multiple Cloud Run replicas, and use optimistic claim updates (`status = 'analyzing_agents'` with `worker_id`) so two replicas never process the same guest case twice.

---

## 6. End-to-End Latency Budget (From Guest Speech/Text to Landlord Screen)

| Stage | Target Latency | Mechanism |
|---|---|---|
| Guest finishes speaking / hits Send | `0.0 s` | Gradio sends audio/text to FastAPI `/intake/*` |
| STT Transcription + FastAPI writes `cases` (`intake`) to ClickHouse | `0.5 – 1.2 s` | Streaming/fast Whisper or Cloud STT + ClickHouse insert |
| GCP Agent Worker picks up case (`2s` poll) & runs Context/Policy/Top-3 Crew | `2.0 – 5.0 s` | Parallel async context queries + LLM Top-3 synthesis |
| ClickHouse persists `case_solutions` (`rank 1..3`) & updates `cases.status` | `< 0.1 s` | `clickhouse-connect` batch insert |
| Supervisor / Landlord Dashboard displays new case + Top-3 cards | `0.0 – 3.0 s` | Next `3s` delta poll hits `changed: true` |
| **Total Guest-to-Landlord End-to-End Refresh** | **~3 – 9 seconds** | Perceived as near-real-time without WebSocket complexity |

---

## 7. Architecture Decision Records (ADRs)

### ADR-001 · `google-adk` + `google-genai` on GCP Cloud Run for Low-Effort Agent Deployment
* **Context:** We need a Python multi-agent runtime that deploys to GCP with minimal infrastructure boilerplate, supports structured Top-3 JSON outputs, and works identically locally and in the cloud.
* **Decision:** Use **Google Agent Development Kit (`google-adk`)** paired with the unified **`google-genai`** SDK, packaged in `agents/` for **Cloud Run** (`min-instances=1`, `--no-cpu-throttling`).
* **Rationale:**
  * `adk deploy cloud_run` (or a simple `gcloud run deploy --source agents/`) handles containerization and Cloud Run deployment in one command.
  * `google-genai` connects to Vertex AI via Application Default Credentials (IAM service account) in GCP—no API key management—and supports Pydantic `response_schema` for reliable Top-3 solution & reasoning-trace outputs.
  * `google-cloud-logging` and `tenacity` add production observability and retry resilience in a few lines of Python.
* **Trade-off:** Ties the default LLM client to Gemini/Vertex AI, though `agents/crew/` can swap to any OpenAI-compatible endpoint via `pydantic-settings` config if needed.

### ADR-002 · ClickHouse (`MergeTree` + `ReplacingMergeTree`) as Unified Operational & Analytical Store
* **Context:** The system must store immutable audit logs (guest messages, AI reasoning traces, decision events) alongside mutable operational state (case status, Top-3 selections, field dispatches) and fast analytical lookups (`people_snapshot`, `reservations_snapshot`).
* **Decision:** Use **ClickHouse** (`clickhouse-connect`) with append-only `MergeTree` for event/trace tables and `ReplacingMergeTree(updated_at)` for mutable state tables.
* **Rationale:** Single database for both operational state and cross-stay analytical queries; `< 10 ms` delta-poll scans; zero extra sync pipeline between OLTP and OLAP.
* **Trade-off:** `ReplacingMergeTree` deduplicates asynchronously during merges, so operational reads must use `FINAL` or `argMax(..., updated_at) GROUP BY id`.

### ADR-003 · Tiered Cursor-Based Delta Polling Over WebSockets
* **Context:** Guests, landlords, and field workers need near-real-time updates (`2–5 s`), while ClickHouse does not push row-change events natively.
* **Decision:** Use tiered cursor polling (`since=<iso_ts>`) backed by a 1-second FastAPI micro-cache on `max(updated_at)`, paired with Streamlit `@st.fragment(run_every=...)` and Gradio `gr.Timer`.
* **Rationale:** Avoids WebSocket connection state, reconnect storms, and Cloud Run sticky-session complexity while delivering `3–9 s` end-to-end updates with ~60-byte no-op responses when idle.
* **Trade-off:** Introduces `2–5 s` UI polling latency compared to sub-second push, which is acceptable for property operations.

### ADR-004 · FastAPI as the Sole Write-Validation Gateway
* **Context:** Multiple frontends (Guest Portal, 4-Tab Landlord Dashboard, Field Worker Portal) mutate case and dispatch states.
* **Decision:** UIs never write directly to ClickHouse; all mutations flow through FastAPI (`backend/`).
* **Rationale:** Centralizes Pydantic validation, enforces the two-step closure gate (`fixed` → `awaiting_guest_confirmation` → `closed`), triggers reactive re-evaluation on `blocked` dispatches, and guarantees every mutation writes a `case_events_log` audit row.

### ADR-005 · Gradio (Guest & Field Portals) + Streamlit (4-Tab Landlord Dashboard)
* **Context:** The Guest and Field portals need native browser audio (`gr.Audio`) and lightweight mobile tap-flows, whereas the Landlord Dashboard needs multi-tab comparisons, tables, and expandable reasoning traces.
* **Decision:** Use **Gradio** for `guest_portal/` and `field_portal/`, and **Streamlit** for `ops_dashboard/`.
* **Rationale:** Pure Python stack with zero custom JavaScript; each framework plays to its strengths (`gr.Audio`/`gr.Timer` vs. `@st.fragment` multi-tab layouts).
* **Trade-off:** Two UI processes to deploy; can be consolidated onto Gradio `gr.Tabs` or React later if single-frontend packaging is preferred.

### ADR-006 · Hybrid Grounded Reasoning for People Auto-Assignment
* **Context:** Assigning cleaners, technicians, and property managers must never hallucinate staff names or schedules, yet pure SQL cannot easily weigh nuanced guest/owner constraints (e.g., owner-entry rules, active job congestion, or specialist fault diagnosis).
* **Decision:** Use a two-step **Resource Reasoning Agent**: (1) a `< 10 ms` ClickHouse scoring query on `people_snapshot` + `field_dispatches` to ground available candidates, followed by (2) an LLM reasoning step to select the best match and explain *why* in `agent_reasoning_traces`.
* **Rationale:** Combines zero-hallucination ClickHouse grounding with contextual reasoning, while keeping a manual override dropdown on Landlord Tab 1.
