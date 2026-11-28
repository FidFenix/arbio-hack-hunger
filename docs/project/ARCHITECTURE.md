# Arbio · System Architecture & Project Structure

This document defines the Python-first technical architecture, directory layout, **ClickHouse** data layer, **Gradio** voice/text interface, **GCP-ready `agents/`** deployment module, and the **polling / refresh strategy** that powers near-real-time updates across the Guest Portal, Supervisor/Landlord Dashboard, and Field Dispatch views.

---

## 1. High-Level Architecture

```mermaid
flowchart TB
    subgraph ClientLayer["Python Frontend Layer"]
        G["Guest Portal (Gradio)<br/>Voice Mic (STT/TTS) + Text Fallback + Photos<br/>Polls case updates every 2s via gr.Timer"]
        D["Supervisor / Landlord & Field Dashboard (Streamlit)<br/>Top-3 Decision Cards, Border Alerts, Field Execution<br/>Polls delta state every 3s via st.fragment(run_every=3)"]
    end

    subgraph BackendLayer["Python Backend Layer (FastAPI)"]
        API["FastAPI Service (backend/)<br/>Auth/Session, Intake Endpoints, Decision API,<br/>Dispatch Router, Delta-Poll Endpoints (/poll/*)"]
    end

    subgraph AgentLayer["GCP Agents Layer (agents/ · Cloud Run)"]
        Worker["Agent Orchestrator Worker<br/>Polls intake & open events every 2s"]
        Watcher["Proactive Border-Case Watcher<br/>Scans telemetry, emails & calendar every 15s"]
        Crew["Multi-Agent Crew<br/>1. Intake & Truth-Check Agent<br/>2. Context & Cross-Stay Memory Agent<br/>3. SOP, Policy & Resource Agent<br/>4. Top-3 Solution Synthesizer"]
        Worker --> Crew
        Watcher --> Crew
    end

    subgraph DataLayer["ClickHouse Database"]
        CH[("ClickHouse Cluster / Cloud<br/>Append-Only Events + ReplacingMergeTree<br/>Sub-10ms Versioned Delta Queries")]
    end

    G <-->|"REST + Audio/Text<br/>(2s status poll)"| API
    D <-->|"GET /api/v1/poll/dashboard?since=ts<br/>(3s delta poll)"| API
    API <-->|"clickhouse-connect<br/>(Parameterized queries)"| CH
    Worker <-->|"Polls pending cases<br/>Writes Top-3 solutions"| CH
    Watcher <-->|"Scans locks, emails,<br/>overlaps, turnarounds"| CH
```

---

## 2. Core Technology Stack

| Layer | Technology | Role |
|---|---|---|
| **Guest Voice & Text UI** | **Gradio** (`gradio`) | Multilingual voice recording (`gr.Audio`), Speech-to-Text / Text-to-Speech, always-available text chat fallback (`gr.Chatbot` + `gr.Textbox`), photo attachments, and `gr.Timer` status polling |
| **Supervisor / Landlord & Field Dashboard** | **Streamlit** (`streamlit`) | Real-time Operations & Landlord Decision Dashboard + Field Execution view using `st.fragment(run_every=...)` for flicker-free partial refreshes |
| **Backend API & State Machine** | **FastAPI + Uvicorn + Pydantic** | Enforces case state transitions, serves REST & delta-poll endpoints, handles audio/text intake, dispatches teams, and syncs knowledge updates |
| **Agent Runtime (GCP)** | **Python Async Agents** (`agents/`) | Isolated agent package packaged with its own `Dockerfile` for **Google Cloud Run** (Worker / Cloud Run Jobs + Gemini / Vertex AI or OpenAI-compatible LLM + STT/TTS) |
| **Database** | **ClickHouse** (`clickhouse-connect`) | High-speed analytical + operational event store (`MergeTree` / `ReplacingMergeTree`) storing seeded PMS data, guest interactions, Top-3 solutions, dispatches, and audit logs |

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
│   │   ├── dispatch.py                # GET /poll/field, PATCH /dispatches/{id}/resolve
│   │   └── simulator.py               # POST /replay/tick (replays SITUATIONS.md events for demos)
│   └── services/
│       ├── state_machine.py           # Validates allowed transitions & 2-step closure gate
│       └── dispatcher.py              # Resolves best people/teams by city, role, shift & language
│
├── frontend/                          # Python UI layer
│   ├── guest_portal/                  # Gradio Guest Voice & Text Web App
│   │   ├── app.py                     # Gradio Blocks UI (Mic + Text Chat + Photo Upload + gr.Timer)
│   │   └── api_client.py              # Calls FastAPI /intake/* and /guest/poll
│   └── ops_dashboard/                 # Streamlit Supervisor/Landlord & Field Dispatch Dashboard
│       ├── app.py                     # Main Streamlit multipage shell & global polling state
│       ├── pages/
│       │   ├── 1_Supervisor_Landlord.py  # Top-3 Solution Cards, Context Brief, Border Alerts
│       │   ├── 2_Field_Dispatch.py       # Apartment job queue & structured resolution form
│       │   └── 3_Situation_Replay.py     # Live hackathon demo controller (replay S01-S14 events)
│       └── components/
│           ├── solution_cards.py      # Side-by-side 3-option comparison & approval button
│           ├── reasoning_trace.py     # "How the Agents Thought" summary, evidence refs & audit log
│           └── context_panel.py       # Transcript, unit history, locks, linked ops emails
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

#### B. Supervisor / Landlord & Field Dashboard (`frontend/ops_dashboard/` — **Streamlit**)
* **Supervisor / Landlord Page:** Displays prioritized active cases and AI-detected border cases, the full context brief (transcript/text, cross-stay history, smart lock status, matched emails), an **"Agent Thinking & Evidence Trace"** panel (`reasoning_trace.py`) explaining how each agent reasoned and which records/SOP rules drove the options, and the **3 AI-generated solution cards** with one-click **"Approve & Dispatch Option X"** (capturing optional decision rationale and digital owner consent if above budget).
* **Decision Traceability & Audit Timeline:** Every case shows a chronological timeline linking *Guest/Signal Trigger → Per-Agent Findings (`trace_id`) → Landlord/Supervisor Selection & Rationale → Dispatched People → Field Resolution → Guest Confirmation*, so any decision can be audited after the fact.
* **Field Dispatch Page:** Filtered view for `Property Management`, `CleanCrew` / `Sauber & Co`, and `Technicians` showing assigned building/apartment jobs and the structured resolution form (who solved it, root cause, parts ETA, cost, photos).
* **Flicker-Free Partial Polling:** Uses `@st.fragment(run_every="3s")` around the live queue and case detail containers rather than reloading the entire script, preserving user scroll position, open modals, and in-progress form inputs.

---

### 4.2 Backend Layer (`backend/` — **FastAPI**)

FastAPI acts as the single write-validation gateway between the UIs and ClickHouse:
* **No direct UI-to-DB writes:** Gradio and Streamlit never mutate ClickHouse directly; all mutations go through FastAPI so Pydantic validation, case state-machine guards, and two-step closure rules (`fix_confirmed AND guest_notified`) are strictly enforced.
* **Lightweight Delta-Poll Endpoints:** Exposes `/api/v1/poll/dashboard?since=<iso_ts>` and `/api/v1/poll/field?team=<team>&since=<iso_ts>` returning an integer `version` / `max_updated_at` plus changed rows only, minimizing payload size on 2–3 second polls.

---

### 4.3 GCP Agents Directory (`agents/` — **Google Cloud Run**)

Keeping `agents/` completely decoupled from `frontend/` and `backend/` allows independent scaling and deployment on GCP:
* **Deployment Target:** **Google Cloud Run (Always-on Worker Service with `min-instances=1`, `--no-cpu-throttling`)** so background loops stay warm for sub-2-second reaction times without cold starts, or triggered via Cloud Pub/Sub + Cloud Scheduler in production.
* **Internal Loops:**
  1. **Intake & Re-evaluation Worker (`2s` poll):** Claims `cases` in status `intake` or `analyzing_agents`, runs Context/Memory → SOP/Policy → Resource Availability → Top-3 Synthesizer, and writes both `case_solutions` (`rank 1..3`) and an immutable `agent_reasoning_traces` summary (`thinking_summary`, per-agent `agent_steps[]`, `evidence_refs[]`, `ruled_out_options[]`) into ClickHouse.
  2. **Proactive Border-Case Watcher (`15s` poll):** Scans `smart_locks` (battery `<= 15%` + tonight arrival), `reservations` (date overlaps), `emails` (unread building notices / door-code changes), and `conversations` (cross-stay precursor keywords), automatically creating `cases` + reasoning trace + Top-3 options before guests complain.
* **Truth-Checking Guardrail:** Before the Intake Agent responds autonomously via voice/text, `truth_checker.py` joins `knowledge` against `units.equipmentAndAmenities`, `cleaning_and_repairs`, and `emails` so outdated KB entries cannot cause bad replies.

---

### 4.4 Database Layer (**ClickHouse**)

ClickHouse is primarily an append-only columnar engine, so the schema uses **append-only event logs (`MergeTree`)** for immutable audit history and **`ReplacingMergeTree(updated_at)`** (queried with `FINAL` or `argMax`) for mutable operational entities (`cases`, `case_solutions`, `field_dispatches`):

| Table | Engine | `ORDER BY` Key | Purpose |
|---|---|---|---|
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
| **Supervisor / Landlord Dashboard (Streamlit)** | `GET /api/v1/poll/dashboard?since=ts` | **3.0 s** | `@st.fragment(run_every="3s")` | New AI Top-3 options appear almost immediately after background agents write to ClickHouse |
| **Field Dispatch View (Streamlit)** | `GET /api/v1/poll/field?team=...&since=ts` | **5.0 s** | `@st.fragment(run_every="5s")` | Near-real-time job assignment after landlord clicks approve, without draining mobile battery |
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
