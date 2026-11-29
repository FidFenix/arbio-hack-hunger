# Arbio · System Architecture & Project Structure

This document defines the technical architecture, directory layout, **ClickHouse** data layer, **Gradium** real-time voice API (low-latency multilingual STT/TTS across Guest, Landlord, and Field Worker), **React Native (Expo)** Mobile Apps (**Guest App** + **Field Worker App**), **React (Vite + TypeScript + Tailwind)** **Supervisor / Landlord Web Dashboard**, **Google Cloud Storage (GCS)** media store, **GCP-ready `agents/`** (with **Gemini 2.5 Flash native video/picture analysis**), and the **polling / refresh strategy** powering near-real-time updates across all roles.

---

## 1. High-Level Architecture

```mermaid
flowchart TB
    subgraph ClientLayer["Frontend Layer (2 React Native Expo Apps + React Web Dashboard)"]
        G["Guest Mobile App (React Native · Expo)<br/>Gradium Real-Time Voice + Video (expo-camera)<br/>+ Pictures (expo-image-picker) + Text Fallback<br/>TanStack Query refetchInterval 2s"]
        D["Supervisor / Landlord Dashboard (React Web · /landlord)<br/>Tab 1: Live Issues + Guest Voice/Chat + Top-3 + Re-Analyze<br/>Tab 2: Active Decisions + Field Updates + Field Voice/Chat<br/>Tab 3: Auto-Resolved + Agent Thoughts<br/>Tab 4: History and Audit<br/>TanStack Query refetchInterval 3–5s"]
        FW["Field Worker Mobile App (React Native · Expo)<br/>Personal jobs + Status tap-flow + Finish/Close<br/>+ Gradium Voice & Chat with Landlord<br/>TanStack Query refetchInterval 5s"]
    end

    subgraph BackendLayer["Python Backend Layer (FastAPI + Gradium + GCS)"]
        API["FastAPI Service (backend/)<br/>Auth/Session, Gradium Real-Time Voice Gateway,<br/>Video/Photo Upload -> GCS, Decision API,<br/>Dispatch Router, Field Status PATCH, Delta-Poll (/poll/*)"]
        GR["Gradium Real-Time Voice API<br/>Low-Latency Multilingual STT & TTS<br/>(Guest <-> Landlord <-> Field Worker)"]
        GCS[("Google Cloud Storage<br/>Guest & Field Video / Photo / Voice Clips")]
        API <--> GR
        API <--> GCS
    end

    subgraph AgentLayer["GCP Agents Layer (agents/ · Cloud Run)"]
        Worker["OrchestratorAgent Worker<br/>Polls intake and open events every 2s (SIMULATED_NOW)"]
        Watcher["BorderCaseWatcherAgent<br/>Pure SQL/Python scan every 15s"]
        Crew["6-Agent POC Crew (google-adk + Gemini 2.5 Flash)<br/>1. IntakeTruthCheckAgent (Gradium STT/TTS + Gemini Video/Photo)<br/>2. AutonomyConfidenceJudgeAgent (>95% accuracy & no field worker gate)<br/>3. ContextPolicyAgent (Memory, SOP, Relocation)<br/>4. ResourceReasoningAssignAgent (ClickHouse + Tavily + LLM)<br/>5. ProposalRankerAgent (Top-3 + Rubric in 1 call)<br/>6. BorderCaseWatcherAgent (15s SQL scanner)"]
        Worker --> Crew
        Watcher --> Crew
    end

    subgraph DataLayer["ClickHouse Database"]
        CH[("ClickHouse Cluster / Cloud<br/>Append-Only Events + ReplacingMergeTree<br/>Sub-10ms Versioned Delta Queries")]
    end

    G <-->|"REST + Gradium Voice + Video/Photo (2s poll)"| API
    D <-->|"GET /api/v1/poll/dashboard + /poll/field + Gradium Voice (3–5s poll)"| API
    FW <-->|"GET /api/v1/field/jobs + PATCH status + Gradium Voice (5s poll)"| API
    API <-->|"clickhouse-connect Parameterized queries"| CH
    Worker <-->|"Polls pending cases Writes Top-3 solutions + reasoning traces"| CH
    Watcher <-->|"Scans locks, emails, overlaps, turnarounds"| CH
```

---

## 2. Core Technology Stack & Python Libraries

| Layer | Technology & Key Python Libraries | Role |
|---|---|---|
| **Real-Time Voice Layer** | **Gradium** (`gradium` Python SDK + streaming WebSocket/REST) | Low-latency multilingual **Speech-to-Text (STT)** and **Text-to-Speech (TTS)** enabling real-time voice communication between **Guest, Supervisor/Landlord, and Field Worker** (plus autonomous AI voice replies), with seamless text fallback if voice fails. |
| **Guest Mobile App (Voice/Video/Photo/Text)** | **React Native + Expo** (`expo-camera`, `expo-image-picker`, `expo-av`, `@tanstack/react-query`) | Mobile guest app supporting **Gradium real-time voice**, short **video recording** (`expo-camera`), **picture capture & gallery upload** (`expo-image-picker`), always-available **text fallback**, and 2s TanStack Query polling—runs in Expo Go. |
| **Supervisor / Landlord Web Dashboard** | **React + Vite + TypeScript + Tailwind CSS** (`@tanstack/react-query`, `react-router-dom`) | Four-tab Operations & Decision Dashboard (**Tab 1** Live issues + Guest ↔ Landlord **Gradium voice & chat** with `<video>`/`<img>` + Top-3 proposals + Re-Analyze loop; **Tab 2** Active decisions + live field status + **Field Worker ↔ Landlord Gradium voice & chat**; **Tab 3** Auto-resolved + agent thoughts; **Tab 4** History & audit). Zero-flicker polling via TanStack Query (`refetchInterval: 3000–5000`). |
| **Field Worker Mobile App** | **React Native + Expo** (`expo-av`, `expo-image-picker`, `@tanstack/react-query`) | Mobile app for cleaners, technicians, and property managers: personal job list (`field_dispatches.assigned_people[]`), tap-to-advance status (`assigned → en_route → in_apartment → fixed / blocked`), **Gradium voice + text chat with the Landlord** (hands-free updates/blockers + optional photos), and structured job completion/close form (`refetchInterval: 5000`). |
| **Backend API & Voice/Media Gateway** | **FastAPI** (`fastapi`, `uvicorn[standard]`, `gradium`, `pydantic>=2`, `pydantic-settings`, `google-cloud-storage`) | Proxies **Gradium** real-time STT/TTS streams (`WS/POST /api/v1/voice/*`), streams uploaded video/photo clips to **GCS** (storing only `media_urls[]` in ClickHouse), enforces state transitions, serves delta-poll endpoints, dispatches teams, and syncs knowledge updates. |
| **Agent Runtime & Multimodal Analysis** | **`google-adk` + `google-genai`** + `gradium`, `tavily-python`, `tenacity`, `pydantic>=2`, `pydantic-settings`, `google-cloud-logging`, `httpx` | **Zero-boilerplate GCP agent stack:** `google-adk` orchestrates the 6-agent crew (`adk deploy cloud_run`); **Gradium** handles real-time multilingual STT/TTS; **`google-genai` (Gemini 2.5 Flash)** natively analyzes guest **video & pictures** (reading `F.28` off boiler displays, inspecting mould/leaks/bites); **`tavily-python`** finds external local specialists when no ClickHouse person is available. |
| **Media Storage & Database** | **ClickHouse** (`clickhouse-connect`) + **Google Cloud Storage (GCS)** | ClickHouse stores operational state + immutable audit logs (`MergeTree` / `ReplacingMergeTree`) with `media_urls[]` references only; GCS stores MP4/audio/image binaries (local disk fallback in dev). |
| **Code & Deployment Security Audit** | **Aikido Security** (GitHub App / CLI + Cloud Build CI gate) | Automated **SAST** (Python & TypeScript vulnerabilities), **SCA** (CVEs in `requirements.txt` & `package.json`), **secret detection** (API keys/ClickHouse creds), **Dockerfile & container image scanning**, and **GCP Cloud Run posture auditing** prior to deployment |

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
│       ├── REQUIREMENTS.md            # Functional & Non-Functional Requirements
│       ├── AGENTS.md                  # Multi-agent roster, orchestrator & Top-3 evaluator design
│       └── DEPLOYMENT.md              # Local, GCP Cloud Run & Aikido security audit guide
├── notebook/                          # EDA & clustering notebooks (main.ipynb, conversations.ipynb)
│
├── agents/                            # [GCP-DEPLOYABLE] Autonomous & background multi-agent package
│   ├── Dockerfile                     # Standalone container for Cloud Run worker / job
│   ├── cloudbuild.yaml                # GCP Cloud Build -> Artifact Registry -> Cloud Run deploy
│   ├── pyproject.toml / requirements.txt
│   ├── config.py                      # Env vars: CLICKHOUSE_*, SIMULATED_NOW, TAVILY_API_KEY, GRADIUM_API_KEY
│   ├── main.py                        # Entrypoint: runs OrchestratorAgent + BorderCaseWatcher loops
│   ├── tools/
│   │   ├── clickhouse_tools.py        # Read/write tools (units, people, emails, locks, memory)
│   │   ├── memory_store.py            # ClickHouse-backed Short-Term (case) & Long-Term (landlord/unit/guest) memory
│   │   ├── tavily_search.py           # tavily-python fallback tool: finds external local specialists online
│   │   ├── truth_checker.py           # Cross-checks KB vs. equipment status, repairs & unread emails
│   │   └── calendar_matcher.py        # Finds available replacement units & staff/technicians
│   ├── crew/
│   │   ├── intake_agent.py            # 1. IntakeTruthCheckAgent: Gradium STT/TTS + Gemini 2.5 Flash video/photo
│   │   ├── autonomy_judge_agent.py    # 2. AutonomyConfidenceJudgeAgent: Computes accuracy (>95%) & no-field-worker gate
│   │   ├── context_policy_agent.py    # 3. ContextPolicyAgent: Cross-stay memory, SOP/SLA & relocation
│   │   ├── resource_agent.py          # 4. ResourceReasoningAssignAgent: ClickHouse lookup + Tavily + LLM
│   │   ├── proposal_ranker_agent.py   # 5. ProposalRankerAgent: Top-3 synthesis + rubric scoring (1 call)
│   │   └── border_watcher.py          # 6. BorderCaseWatcherAgent: Deterministic 15s SQL scanner
│   └── media/
│       ├── gradium_voice.py           # Gradium real-time streaming STT & TTS client (Guest/Landlord/Field)
│       └── multimodal.py              # Loads GCS video/picture URI into Gemini 2.5 Flash Part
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
│   │   ├── voice.py                   # WS/POST /voice/stt, POST /voice/tts (Gradium real-time proxy for all 3 roles)
│   │   ├── guest.py                   # POST /intake/media (video/photo/audio -> GCS), POST /intake/text, GET /guest/poll
│   │   ├── dashboard.py               # GET /poll/dashboard, GET /cases/{id}/progress/stream (SSE live agent steps),
│   │   │                              # POST /cases/{id}/select-option, POST /cases/{id}/messages, POST /cases/{id}/reanalyze
│   │   ├── dispatch.py                # GET /field/jobs, GET /poll/field, PATCH /dispatches/{id}/status,
│   │   │                              # POST /dispatches/{id}/messages (Field Worker <-> Landlord voice/text)
│   │   └── simulator.py               # POST /replay/tick (replays SITUATIONS.md events for demos)
│   └── services/
│       ├── gradium_voice.py           # Shared Gradium real-time STT/TTS streaming wrapper
│       ├── state_machine.py           # Validates allowed transitions & 2-step closure gate
│       └── dispatcher.py              # Resolves best people/teams by city, role, shift & language
│
├── frontend/                          # Unified TypeScript Frontend Layer (2 Expo Apps + React Web)
│   ├── guest_app/                     # React Native (Expo) Guest Voice, Video, Photo & Text Mobile App
│   │   ├── package.json               # expo, expo-camera, expo-image-picker, expo-av, @tanstack/react-query
│   │   └── src/
│   │       ├── screens/GuestChatScreen.tsx    # Gradium voice + two-way chat + video/photo composer + 2s poll
│   │       ├── components/VideoRecorderModal.tsx # expo-camera video & photo capture + expo-image-picker gallery
│   │       └── api/client.ts          # Gradium voice stream + multipart media upload + /intake/text + /guest/poll
│   ├── field_app/                     # React Native (Expo) Field Worker Mobile App
│   │   ├── package.json               # expo, expo-av, expo-image-picker, @tanstack/react-query
│   │   └── src/
│   │       ├── screens/FieldJobsScreen.tsx    # Personal job list + status tap-flow + Finish/Close form (5s poll)
│   │       ├── components/LandlordChatPanel.tsx # Private Field Worker <-> Landlord Gradium voice + text chat
│   │       └── api/client.ts          # GET /field/jobs, PATCH status, Gradium voice + POST /dispatches/{id}/messages
│   └── web_app/                       # React + Vite + TypeScript + Tailwind Supervisor/Landlord Dashboard
│       ├── package.json               # react, react-router-dom, @tanstack/react-query, tailwindcss
│       ├── Dockerfile                 # Multi-stage Vite build -> Nginx static serve for Cloud Run
│       └── src/
│           ├── api/client.ts          # Typed FastAPI client (/poll/*, /cases/*, /dispatches/*)
│           ├── pages/landlord/        # 4-Tab Supervisor / Landlord Dashboard
│           │   ├── LiveIssuesTab.tsx      # Tab 1: Incoming issues + Guest Chat + Top-3 + Re-Analyze (3s poll)
│           │   ├── ActiveDecisionsTab.tsx # Tab 2: Approved decisions + live field updates + Field Chat (3s poll)
│           │   ├── AutoResolvedTab.tsx    # Tab 3: Agent-resolved + reasoning + team status (5s poll)
│           │   └── HistoryAuditTab.tsx    # Tab 4: Closed-case archive & audit timeline
│           └── components/
│               ├── AgentProgressStepper.tsx   # Live SSE stepper showing Orchestrator & sub-agent actions while analyzing
│               ├── SolutionCards.tsx          # Side-by-side Top-3 (incl. Ask-More-Info, Tavily badge, expertise/due_at)
│               ├── LandlordReanalyzeBox.tsx   # Additional-context textarea + "Submit & Re-Analyze" loop
│               ├── DispatchTracker.tsx        # Live field worker status stepper, ETA, notes & Field <-> Landlord chat
│               ├── ReasoningTracePanel.tsx    # "How the Agents Thought" summary, evidence refs & ruled-out paths
│               ├── GuestChatPanel.tsx         # Two-way Guest <-> Landlord live chat with video/photo players (3s poll)
│               └── ContextPanel.tsx           # Unit history, building_part, locks, linked ops emails
│
├── db/                                # ClickHouse schemas & data loader
│   ├── schema.sql                     # ClickHouse DDL (MergeTree & ReplacingMergeTree tables)
│   └── seed_from_data.py              # Loads data/*.json snapshot into ClickHouse
│
├── tests/                             # Unit & integration tests (state machine, truth check, replay)
├── requirements.txt                   # Shared workspace Python dependencies
└── docker-compose.yml                 # Local dev orchestration (ClickHouse + FastAPI + React Web; Expo runs via npx expo start)
```

---

## 4. Layer Responsibilities

### 4.1 Frontend Layer (Unified TypeScript: React Native Expo + React Web + Gradium Voice)

#### A. Guest Mobile App (`frontend/guest_app/` — **React Native · Expo**)
* **Why React Native (Expo) + Gradium:** Combines **Gradium's low-latency real-time voice API** (streaming multilingual STT/TTS for natural voice conversations) with **`expo-camera`** video recording and **`expo-image-picker`** picture capture—running directly in **Expo Go**.
* **Resilient Voice + Video + Picture + Text UX:**
  * Guests tap **Speak (Gradium Real-Time Voice)**, **Record Video** (`expo-camera`), **Take / Upload Picture** (`expo-image-picker`), or type in the **Text Chat** box.
  * Voice streams through FastAPI → **Gradium STT** (with real-time transcript) and AI/Landlord replies play back via **Gradium TTS**; video/picture files stream to **GCS** (`media_urls[]`).
  * If mic/camera permissions are denied or bandwidth is low, the guest seamlessly falls back to text chat while preserving the full thread.
* **Polling:** Uses TanStack Query (`refetchInterval: 2000` active / `10000` idle) bound to `session_id` to receive AI Agent and direct Landlord text/voice replies.

#### B. Supervisor / Landlord Web Dashboard (`frontend/web_app/` — **React + Vite + TypeScript + Tailwind**)

A dedicated React SPA using **TanStack Query** (`refetchInterval`) for flicker-free background polling—so live Guest ↔ Landlord chat, Field Worker ↔ Landlord chat, Re-Analyze textareas, dropdowns, and scroll positions are **never** interrupted when new data arrives.

**Tab 1 — "Live Issues & Agent Proposals"** (`pages/landlord/LiveIssuesTab.tsx`)
* Real-time queue of cases in `analyzing_agents` and `awaiting_landlord_decision` status, sorted by urgency score (`refetchInterval: 3000`).
* Clicking a row opens the split-screen **Case Detail View** with:
  * **Live Agent Progress Stepper** (`components/AgentProgressStepper.tsx`): whenever a case is in `analyzing_agents` (initial intake, after a **Re-Analyze** submission, or after a field **`blocked`** event), subscribes via SSE (`GET /api/v1/cases/{id}/progress/stream`) and displays live orchestrator & sub-agent status messages (`running` spinner → `done` checkmark + 1-line finding) until the Top-3 cards appear.
  * **Interactive Guest ↔ Landlord Chat** (`components/GuestChatPanel.tsx`): live two-way stream of `guest_interactions` (`sender_role`: `guest` / `ai_agent` / `landlord`) covering messages before, during, and after the issue—rendering inline HTML5 `<video controls>`, `<audio controls>`, and lightbox `<img>` picture previews loaded from GCS, plus a **reply box** (`POST /api/v1/cases/{id}/messages`) so the landlord can chat back and forth with the guest directly. A non-intrusive toast fires on new guest arrivals.
  * **Root-Cause Context Card** (`components/ContextPanel.tsx`): unit, `building_part`, reservation, smart lock state, maintenance history, matched ops emails.
  * **"How the Agents Thought" Reasoning Panel** (`components/ReasoningTracePanel.tsx`): transparent, human-readable per-agent finding bullets, clickable evidence citations, ranking rationale, and ruled-out alternatives sourced from `agent_reasoning_traces`.
  * **Three AI-Generated Solution Cards** (`components/SolutionCards.tsx`): side-by-side with cost, ETA, policy badge, and **pre-assigned people pre-filled** (`name`, `source` badge including *"External Web Match (Tavily)"*, `expertise`, `due_at`). An option may also be an **"Ask Guest for More Info"** action (`action_type = 'request_info'`). Landlord can override suggested people via a dropdown before approving.
  * **Landlord Context & Iterative Re-Analysis Box** (`components/LandlordReanalyzeBox.tsx`): a dedicated textarea where the landlord supplies additional context/constraints and clicks **"Send Context & Re-Analyze"** (`POST /api/v1/cases/{id}/reanalyze`), transitioning the case back to `analyzing_agents` so the crew produces a fresh Top-3 set—repeating until the landlord approves a solution or assigns someone.
* **"Approve & Dispatch Option X"** triggers `POST /api/v1/cases/{id}/select-option`, writing the decision audit entry, moving the case into **Tab 2**, and firing team dispatch.

**Tab 2 — "Active Decisions & Field Updates"** (`pages/landlord/ActiveDecisionsTab.tsx`)
* Live tracker for **decisions already made** (`dispatched`, `in_progress_field`, `awaiting_guest_confirmation`, `refetchInterval: 3000`).
* Shows the approved option, decision maker, dispatched people (`assigned_people[]`), live **Field Worker Updates & Private Field ↔ Landlord Chat** (`components/DispatchTracker.tsx`: status stepper `assigned → en_route → in_apartment → fixed / parts_ordered / blocked`, ETA, notes, parts, cost, plus a two-way chat box linked to `dispatch_messages` so the landlord and technician can coordinate privately without exposing internal messages to the guest), and the embedded **Guest ↔ Landlord Chat** (`components/GuestChatPanel.tsx`).

**Tab 3 — "Auto-Resolved by Agents"** (`pages/landlord/AutoResolvedTab.tsx`)
* Pure AI self-service cases (`ai_self_service_attempt` / `self_resolved`) persisted in ClickHouse and approved by **`AutonomyConfidenceJudgeAgent`** **if and only if `accuracy_score > 95%` and `requires_field_worker == false`** (`refetchInterval: 5000`), showing the judge's accuracy score, full agent reasoning ("How it thought"), message sent, and guest confirmation. If the guest replies that the problem persists, the case automatically escalates to **Tab 1** with full conversation history.

**Tab 4 — "History & Audit"** (`pages/landlord/HistoryAuditTab.tsx`)
* Searchable archive of all closed cases with full `case_events_log` decision audit timeline, `resolved_by[]`, and knowledge-sync events.

#### C. Field Worker Mobile App (`frontend/field_app/` — **React Native · Expo**)
* Native mobile app (Expo Go compatible) for **cleaners**, **technicians**, and **internal property managers**.
* **Login & Personal Job Queue:** Field workers authenticate with their `person_id` or team code and see only jobs in `field_dispatches.assigned_people[]` (`refetchInterval: 5000`).
* **Private Field Worker ↔ Landlord Voice & Chat (`LandlordChatPanel.tsx`):** Two-way **Gradium real-time voice** (hands-free voice notes / STT + TTS) and text chat (`POST /api/v1/dispatches/{id}/messages` → ClickHouse `dispatch_messages`) so the field worker can report blockers, explain why a problem cannot be solved on site, request owner approval, or attach diagnostic/proof photos (`expo-image-picker`) directly to the landlord on Tab 2.
* **Status Tap-Flow & Job Closure:** One tap per stage (`assigned → en_route → in_apartment → fixed / blocked / parts_ordered`) firing `PATCH /api/v1/dispatches/{id}/status`. If marked `blocked`, FastAPI transitions the linked `case` to `analyzing_agents` so `OrchestratorAgent` generates fresh Top-3 recovery options for Tab 1. Tapping **`Finish & Close Job`** (`fixed`) submits the structured resolution record (root cause, work performed, parts, actual cost EUR, follow-up needed?) and triggers the Process 5 closure gate.

---

### 4.2 Backend Layer (`backend/` — **FastAPI**)

FastAPI acts as the single write-validation gateway between the UIs and ClickHouse:
* **No direct UI-to-DB writes:** React Native and React Web never mutate ClickHouse directly; all mutations go through FastAPI so Pydantic validation, GCS media uploads, case state-machine guards, and two-step closure rules (`fix_confirmed AND guest_notified`) are strictly enforced.
* **Lightweight Delta-Poll Endpoints:** Exposes `/api/v1/poll/dashboard?since=<iso_ts>` (Tab 1 & Guest ↔ Landlord chat), `/api/v1/poll/field?status=active_decisions&since=<iso_ts>` (Tab 2 live updates & Field ↔ Landlord chat), `/api/v1/poll/field?status=auto_resolved&since=<iso_ts>` (Tab 3 team status), and `/api/v1/field/jobs?person_id=<id>&since=<iso_ts>` + `PATCH /api/v1/dispatches/{id}/status` + `POST /api/v1/dispatches/{id}/messages` (Field Worker Mobile App), returning an integer `version` / `max_updated_at` plus changed rows only, minimizing payload size on 2–5 second polls.

---

### 4.3 GCP Agents Directory (`agents/` — **Google Cloud Run · Event-Driven**)

Keeping `agents/` completely decoupled from `frontend/` and `backend/` allows independent scaling and deployment on GCP:
* **Deployment Target:** **Google Cloud Run (Event-Driven HTTP Service — scales to zero when idle)** receiving `POST /trigger` (`{"case_id": "..."}`) from `arbio-backend` (`backend/services/agent_trigger.py`) **only when a conversation state actually changes** (new non-duplicate guest text/media, guest follow-up/escalation, Landlord Re-Analyze, or SLA Chaser escalation).
* **Zero Idle Polling:** No continuous 2s/15s polling loops run in production. `arbio-agents` performs a single one-time startup check for any pending `intake` cases or unprocessed `external_signals`, then sleeps completely idle (`0` SQL queries/sec, `0` LLM calls) until woken by `POST /trigger`.
* **Live Multimodal LLM Reasoning (`gemini-3.8-flash`):** `agents/tools/gemini_client.py` calls **Gemini `3.8-flash`** in structured JSON mode across `IntakeTruthCheckAgent`, `ResourceReasoningAssignAgent`, and `ProposalRankerAgent`, with deterministic safety guardrails and fallback. Attached images, videos, and audio are downloaded from **`gs://bucket_leito`** via `agents/media/multimodal.py` (`types.Part.from_bytes`) and analyzed natively to produce `visual_findings` shown inside **"How the Agents Thought"**.
* **Thread-Safe ClickHouse Clients:** Both `backend/db/client.py` and `agents/tools/clickhouse_tools.py` use `threading.local()` ClickHouse sessions so parallel agents (`ContextPolicyAgent` + `ResourceReasoningAssignAgent`) never collide on a shared session.
* **Truth-Checking & Duplicate Guardrails:** `truth_checker.py` validates KB facts against live unit/email state, while `_processed_fingerprints` in `agents/main.py` prevents redundant agent runs on identical repeat queries.

---

### 4.4 Database Layer (**ClickHouse**)

ClickHouse is primarily an append-only columnar engine, so the schema uses **append-only event logs (`MergeTree`)** for immutable audit history and **`ReplacingMergeTree(updated_at)`** (queried with `FINAL` or `argMax`) for mutable operational entities (`cases`, `case_solutions`, `field_dispatches`):

| Table | Engine | `ORDER BY` Key | Purpose |
|---|---|---|---|
| `people_snapshot` | `ReplacingMergeTree(updated_at)` | `(person_id)` | Seeded from `people.json`. `person_id`, `name`, `department`, `city`, `languages[]`, `shift_availability`, `experience_tags[]`, `is_available`. Queried by `ResourceReasoningAssignAgent`. |
| `units_snapshot` | `ReplacingMergeTree(updated_at)` | `(unit_id)` | Portfolio hierarchy, **`building_part`** (`Vorderhaus`/`Hinterhaus`), **`owner_budget_limit_eur`**, equipment status (`operational` / `out_of_order`), smart-lock telemetry (`smart_locks.json`) |
| `reservations_snapshot` | `ReplacingMergeTree(updated_at)` | `(unit_id, arrival_date, reservation_id)` | Reservations, payment & lifecycle states, double-booking detection |
| `knowledge_base` | `ReplacingMergeTree(updated_at)` | `(unit_id, knowledge_id)` | Seeded from `knowledge.json`; truth-checked and flagged stale on asset/code changes |
| `external_signals` | `ReplacingMergeTree(updated_at)` | `(signal_type, received_at, signal_id)` | Unlinked ops emails, smart-lock battery events, `cleaning_and_repairs` records, situation replay events |
| `cases` | `ReplacingMergeTree(updated_at)` | `(case_id)` | Core ticket state machine (incl. `awaiting_guest_input`), `impacted_reservation_ids[]`, `accuracy_score`, root cause, owner consent, selected option. Queried via `ORDER BY updated_at DESC LIMIT 1 BY case_id`. |
| `guest_interactions` | `MergeTree` | `(case_id, created_at, interaction_id)` | Immutable two-way log (`sender_role`: `guest`/`ai_agent`/`landlord`) of Gradium voice transcripts, video/picture/audio `media_urls[]` (`gs://bucket_leito/intake/...`), `visual_findings` & text messages |
| `case_solutions` | `ReplacingMergeTree(updated_at)` | `(case_id, rank, solution_id)` | Top 3 ranked options per case + `trace_id`, `score_breakdown`, `assigned_people[]` (`person_id`, `name`, `expertise`, `due_at`), rationale, landlord selection & decision note |
| `agent_reasoning_traces` | `MergeTree` | `(case_id, created_at, trace_id)` | Immutable "how the agents thought" summary, per-agent steps (incl. `visual_findings`), cited evidence IDs & ruled-out options |
| `agent_memory` | `ReplacingMergeTree(updated_at)` | `(memory_scope, entity_id, memory_key)` | Persistent short-term (`case`) & long-term (`landlord`/`unit`/`guest`) agent memory tracking guest messages, landlord Re-Analyze notes, SLA chaser notes & preferences |
| `field_dispatches` | `ReplacingMergeTree(updated_at)` | `(dispatch_id)` | Building/apartment team assignments, same-building merged visits, responsible people, and resolution records. Queried via `ORDER BY updated_at DESC LIMIT 1 BY dispatch_id`. |
| `dispatch_messages` | `MergeTree` | `(dispatch_id, created_at, message_id)` | Immutable private two-way chat between Field Worker and Landlord (`sender_role`: `field_worker`/`landlord`, `text`, `media_urls[]`) — never exposed to the guest |
| `case_events_log` | `MergeTree` | `(case_id, event_ts)` | Full immutable audit trail (`actor_type`, `actor_id`, `action`, `trace_id`, `payload`) powering delta polling & decision traceability |

#### Concrete Pydantic / JSON Contracts (`backend/models/schemas.py`)

```json
// Example case_solutions row (Option 1 for S01: Lindenhof Loft 31 F.28 boiler)
{
  "solution_id": "sol-f28-opt1",
  "case_id": "cas-3eeb36b503f1",
  "trace_id": "trc-20261128-0915",
  "rank": 1,
  "title": "Weekend emergency boiler repair + 2nd electric heater",
  "strategy": "Dispatch gas boiler specialist today and deliver 2nd electric heater immediately for toddler family.",
  "estimated_cost_eur": 260.0,
  "eta": "2026-11-28T13:00:00+01:00",
  "requires_owner_consent": true,
  "score_breakdown": {
    "safety": 90, "speed": 95, "policy": 85, "cost": 70, "review_risk": 85, "total": 87.0
  },
  "assigned_people": [
    {
      "person_id": "ee1603d1d91df0af67ac0065",
      "name": "Sophie Wendt",
      "role": "Field Ops Berlin",
      "expertise": "On-site field ops, car & spare keys box",
      "due_at": "2026-11-28T11:00:00+01:00",
      "assignment_reason": "On call Sat 28.11 (Jonas Albrecht is Mon-Fri only)."
    },
    {
      "person_id": "b70fe5232d0d2703da973a5d",
      "name": "Haustechnik Kowalczyk",
      "role": "Technician",
      "source": "partner",
      "expertise": "Heating & gas boilers (Vaillant ecoTEC)",
      "due_at": "2026-11-28T13:00:00+01:00",
      "contact_ref": "+49 30 23125 986",
      "assignment_reason": "Main Berlin gas boiler partner; serviced this exact 2009 unit on Nov 12. (If unavailable, Tavily fallback populates source='external_web_tavily' with website/phone URL.)"
    }
  ],
  "draft_guest_msg": "Hi Anna, Sophie is bringing a 2nd heater by 11:00 and our boiler technician Kowalczyk is confirmed by 13:00."
}
```

```json
// Example agent_reasoning_traces row
{
  "trace_id": "trc-20261128-0915",
  "case_id": "cas-3eeb36b503f1",
  "trigger_event": "guest_intake_f28_reset_failed",
  "thinking_summary": "Chronic 2009 Vaillant boiler in Hinterhaus Loft 31 (not affected by Vorderhaus pump email 9acba215). Urgent due to 15C + 2yo child; Sophie Wendt assigned for Sat on-call.",
  "agent_steps": [
    {"agent_name": "ContextPolicyAgent", "finding": "Linked Nov 12 jobId 31360996 + 4,380 EUR quote; ruled out Vorderhaus email 9acba215.", "evidence_refs": ["jobId:31360996", "email:9acba215"]},
    {"agent_name": "ResourceReasoningAssignAgent", "finding": "Assigned Sophie Wendt (Sat on-call) + Haustechnik Kowalczyk (boiler specialist).", "evidence_refs": ["person:ee1603d1d91df0af67ac0065", "person:b70fe5232d0d2703da973a5d"]}
  ],
  "ruled_out_options": [
    {"option": "Autonomous boiler reset via chat", "reason": "Guest already confirmed reset failed twice."}
  ]
}
```

---

## 5. Polling & Refresh Architecture (Near-Real-Time UX)

Because ClickHouse is optimized for fast columnar scans rather than WebSocket push triggers, near-real-time synchronization is achieved via **tiered, delta-based polling** designed to feel instant (`~2–3s` end-to-end) without overloading ClickHouse or causing UI flicker.

### 5.1 Polling Cadence Matrix

| Consumer | Target Endpoint / Query | Interval | Trigger / Mechanism | Why This Interval |
|---|---|---|---|---|
| **Guest Mobile App (React Native · Expo)** | `GET /api/v1/guest/poll?session_id=...&since=ts` | **2.0 s** (active chat/triage)<br>**10.0 s** (idle/closed) | TanStack Query `refetchInterval` | Feels conversational when waiting for AI or landlord replies while keeping idle sessions cheap |
| **Landlord Tab 1 — Live Agent Progress (SSE)** | `GET /api/v1/cases/{id}/progress/stream` | **300–500 ms** *(only while `analyzing_agents`)* | FastAPI `StreamingResponse` (SSE) + `EventSource` | Streams live `google-adk` agent/tool step messages to `AgentProgressStepper.tsx` while the landlord waits for Top-3 options, then closes automatically |
| **Landlord Tab 1 (React `/landlord`)** | `GET /api/v1/poll/dashboard?since=ts` | **3.0 s** | TanStack Query `refetchInterval: 3000` | New AI Top-3 options and Guest ↔ Landlord chat messages appear immediately with zero textarea focus loss |
| **Landlord Tab 2 (React `/landlord`)** | `GET /api/v1/poll/field?status=active_decisions&since=ts` | **3.0 s** | TanStack Query `refetchInterval: 3000` | Landlord sees live status updates, ETA, and notes from the people fixing the issue within 3 s |
| **Landlord Tab 3 (React `/landlord`)** | `GET /api/v1/poll/field?status=auto_resolved&since=ts` | **5.0 s** | TanStack Query `refetchInterval: 5000` | Field team live status updates on auto-resolved dispatches visible within 5 s of field worker tapping status |
| **Field Worker Mobile App (React Native · Expo)** | `GET /api/v1/field/jobs?person_id=...&since=ts` | **5.0 s** | TanStack Query `refetchInterval: 5000` | Field workers receive new job assignments and Landlord chat replies within 5 s; battery-friendly on mobile |
| **GCP Agent Intake Worker** | ClickHouse `SELECT ... FROM cases FINAL WHERE status IN ('intake','analyzing_agents')` | **2.0 s** (with exponential backoff up to `8s` when idle) | Async `asyncio` loop in Cloud Run | Picks up escalated voice, video, photo, or text problems within 2 seconds |
| **GCP Border-Case Watcher** | ClickHouse scan across `smart_locks`, `reservations`, `external_signals`, `conversations` | **15.0 s** | Async `asyncio` loop in Cloud Run | Catches battery alerts, double bookings, and unread emails promptly without noisy polling |
| **ClickHouse Seed / Static Cache** | `units`, `people`, `knowledge` metadata | **60.0 s** (or on explicit knowledge-sync event) | TanStack Query `staleTime: 60000` + FastAPI cache | Static reference tables rarely change; caching avoids redundant DB reads on every 3s poll |

### 5.2 Polling Implementation (POC vs. Production Hardening)

1. **POC Baseline (Day-1 Build):**
   * At hackathon scale (~10 units, ~95 reservations, ~39 conversations), direct parameterized ClickHouse queries (`FINAL` / `argMax`) return in **`< 2–5 ms`**, so simple cursor queries (`WHERE updated_at > :since`) work out of the box.
   * **State Preservation During Refresh (Zero Form Loss):** In both React Web and React Native, TanStack Query updates only subscribed list/chat components while local React state keeps chat inputs, Re-Analyze textareas, and people-override dropdowns untouched. Video/audio files are fetched on-demand from GCS URLs—never embedded in poll payloads.
2. **Production Hardening (Deferred Post-POC):**
   * **1-Second FastAPI Micro-Cache:** Cache `SELECT max(updated_at), count() FROM cases FINAL` in memory for 1 s so many concurrent dashboard tabs share one query and receive `{"changed": false}` (~60 bytes) when idle.
   * **Multi-Replica Claim Locking & Jitter:** Add `±10%` random jitter and optimistic claim updates (`status = 'analyzing_agents'` with `worker_id`) when scaling Cloud Run beyond `1` worker replica.

---

## 6. End-to-End Latency Budget (From Guest Speech/Text to Landlord Screen)

| Stage | Target Latency | Mechanism |
|---|---|---|
| Guest finishes recording video/voice or hits Send | `0.0 s` | Expo app uploads media to FastAPI `/intake/media` (or `/intake/text`) |
| Media upload to GCS + FastAPI writes `cases` (`intake`) to ClickHouse | `0.8 – 2.0 s` | Multipart stream to GCS + ClickHouse insert (`media_urls[]` only) |
| GCP Agent Worker picks up case (`2s` poll) & runs Gemini 2.5 Flash native video/audio + Context/Resource/Ranker | `2.5 – 6.0 s` | Native multimodal video/audio analysis + parallel tools + Top-3 synthesis |
| ClickHouse persists `case_solutions` (`rank 1..3`) & updates `cases.status` | `< 0.1 s` | `clickhouse-connect` batch insert |
| Supervisor / Landlord Dashboard displays new case + video player + Top-3 cards | `0.0 – 3.0 s` | Next `3s` delta poll hits `changed: true` |
| **Total Guest-to-Landlord End-to-End Refresh** | **~4 – 11 seconds** | Near-real-time including native video analysis without WebRTC complexity |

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
* **Decision:** Use tiered cursor polling (`since=<iso_ts>`) via **TanStack Query (`refetchInterval`)** across both React Native and React Web, with an optional 1-second FastAPI micro-cache for production scale.
* **Rationale:** Avoids WebSocket connection state, reconnect storms, and Cloud Run sticky-session complexity while delivering `4–11 s` end-to-end updates with zero UI flicker.
* **Trade-off:** Introduces `2–5 s` UI polling latency compared to sub-second push, which is acceptable for property operations.

### ADR-004 · FastAPI as the Sole Write-Validation & Media Gateway
* **Context:** Both frontends (React Native Guest App and React Ops/Field Web App) upload media and mutate case/dispatch states.
* **Decision:** UIs never write directly to ClickHouse; all mutations and video/photo/audio uploads flow through FastAPI (`backend/`), which streams binaries to **GCS** and stores only `media_urls[]` in ClickHouse.
* **Rationale:** Keeps ClickHouse lean, centralizes Pydantic validation, enforces the two-step closure gate (`fixed` → `awaiting_guest_confirmation` → `closed`), triggers reactive re-evaluation on `blocked` dispatches, and guarantees every mutation writes a `case_events_log` audit row.

### ADR-005 · Gradium Real-Time Voice API + React Native Expo (`guest_app` & `field_app`) + React Web Landlord Dashboard
* **Context:** Guests, Landlords, and Field Workers all need low-latency multilingual **voice communication** (STT + TTS), while Guests also record video/pictures (`expo-camera`, `expo-image-picker`) and Landlords manage a 4-Tab web dashboard.
* **Decision:** Use **Gradium** (`gradium` SDK behind FastAPI `services/gradium_voice.py`) as the unified real-time voice layer across all three roles; build `frontend/guest_app/` and `frontend/field_app/` in **React Native (Expo)**; serve the 4-Tab Landlord Dashboard from **`frontend/web_app/`** (React + Vite + Tailwind); and use **Gemini 2.5 Flash** for native video/picture visual analysis via GCS.
* **Rationale:** 100% TypeScript frontend stack, ultra-low-latency multilingual voice across Guest ↔ Landlord ↔ Field Worker, and clean isolation between Guest chat (`guest_interactions`) and Field chat (`dispatch_messages`).

### ADR-006 · Hybrid Grounded Reasoning for People Auto-Assignment
* **Context:** Assigning cleaners, technicians, and property managers must never hallucinate staff names or schedules, yet pure SQL cannot easily weigh nuanced guest/owner constraints (e.g., owner-entry rules, active job congestion, or specialist fault diagnosis).
* **Decision:** Use a two-step **Resource Reasoning Agent**: (1) a `< 10 ms` ClickHouse scoring query on `people_snapshot` + `field_dispatches` (plus same-building active dispatch merge checks) to ground available candidates, followed by (2) a **Gemini `3.8-flash`** reasoning step to select the best match and explain *why* in `agent_reasoning_traces`.
* **Rationale:** Combines zero-hallucination ClickHouse grounding with contextual reasoning, while keeping a manual override dropdown on Landlord Tab 1.

### ADR-007 · Event-Driven Agent Trigger (`POST /trigger`) & GCS Media Proxy (`gs://bucket_leito`)
* **Context:** Continuous 2s/15s polling loops wasted Cloud Run CPU/ClickHouse queries when idle, and browser/API clients could not directly render `gs://` URLs or pass `gs://` URIs to `GEMINI_API_KEY` without Vertex AI.
* **Decision:**
  1. Replace continuous agent polling with an **event-driven `POST /trigger`** endpoint on `arbio-agents`, invoked fire-and-forget by `arbio-backend` (`backend/services/agent_trigger.py`) strictly when a conversation state changes (`intake`, `analyzing_agents`, `reanalyze`, `guest-confirm` escalation, or SLA Chaser escalation).
  2. Store all guest photos, videos, and audio in **GCS (`gs://bucket_leito/intake/...`)**; stream them to the Landlord Dashboard via `GET /api/v1/media?uri=gs://...`; and download bytes via `google-cloud-storage` into `types.Part.from_bytes(...)` for **Gemini `3.8-flash`** multimodal analysis.
* **Rationale:** Zero idle LLM/DB cost, Cloud Run scale-to-zero compatibility, seamless browser playback of `<img>`/`<video>`/`<audio>`, and universal compatibility with both `GEMINI_API_KEY` and Vertex AI.
