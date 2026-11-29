# Arbio Operations — Autonomous Guest Support & Multi-Agent Field Dispatch

> *"Fix the guest's problem without a person if you can. When you cannot, take the grunt work off the person who steps in, and chase the fix through the teams until it is actually done."*

An end-to-end, event-driven multi-agent hospitality operations platform built for short-term rental management. Guests report issues via **text, real-time voice, photos, or videos**; an **AI agent crew** resolves verified self-service questions automatically (`> 95%` accuracy, zero hallucinations), asks targeted clarifying questions when details are missing, merges same-building technician visits automatically, and gives landlords ranked Top-3 proposals with live field tracking and SLA chasing until the guest confirms the fix.

---

## Key Capabilities

- **Autonomous Self-Service (`> 95%` Gate):** `AutonomyConfidenceJudgeAgent` only auto-resolves when `accuracy_score > 95%` **and** `requires_field_worker == false`, strictly grounded in ClickHouse `knowledge_base` (zero hallucinated Wi-Fi passwords or door codes).
- **Event-Driven Multi-Agent Reasoning (`Gemini 3.8 Flash`):** Zero idle polling — `arbio-backend` wakes `arbio-agents` via `POST /trigger` only when a conversation state changes. Agents analyze text, **photos, videos, and audio** stored in Google Cloud Storage (`gs://bucket_leito`) and surface **Image / Media Analysis** inside *"How the Agents Thought"*.
- **Smart Clarification (`awaiting_guest_input`):** For vague non-emergency reports, the AI asks a concise diagnostic follow-up question in the guest's language before recommending a paid dispatch.
- **Same-Building Automatic Dispatch Merging:** If an already-assigned field worker is scheduled to visit the same building (`property_id`) after a new request arrives and has matching expertise, the agent merges both requests onto that worker's visit (rendered as a **two-box Merged Visit** card in the Field Worker App).
- **4-Tab Landlord Operations Dashboard:**
  1. **Live Issues & Proposals** — Priority-sorted queue, auto-focus on new guest requests, live Operations KPI bar, recurring unit fault badges (`≥ 2x`), Top-3 High-to-Low scored proposals, and iterative Re-Analyze loop.
  2. **Active Decisions & Field Updates** — Private Landlord ↔ Field Worker chat, **Proactive SLA Chaser** (`Ping Worker` & `Escalate & Backup`), and merged-visit indicators.
  3. **Auto-Resolved (`> 95%`)** — Audit view of AI-handled cases.
  4. **History & Audit** — Read-only archive of closed cases with frozen resolution times.
- **Closed-Loop Verification:** One-tap **"Yes, it's fixed! / Still not fixed"** confirmation banner in the Guest App and **"Close as Solved"** in the Landlord Dashboard cleanly archive solved issues into Tab 4 and clear them from active Guest and Field Worker views.

---

## System Interaction Flow (Guest ↔ AI Agents ↔ Landlord ↔ Field Worker)

```mermaid
flowchart TD
    Guest["🧳 Guest Mobile App\n(Text · Gradium Voice · Photo · Video)"]
    Backend["⚡ FastAPI Gateway\n(Validation · GCS Media · Event Trigger)"]
    Agents["🤖 Event-Driven Multi-Agent Crew\n(Gemini 3.8 Flash + ClickHouse + Tavily)"]
    Judge{"Autonomy Gate\n>95% & No Field Worker?"}
    Merge{"Same-Building Worker\nScheduled After Request?"}
    Landlord["🏠 Landlord 4-Tab Web Dashboard\n(KPIs · Top-3 Proposals · SLA Chaser)"]
    Field["👷 Field Worker Mobile App\n(Merged Building Boxes · Status · Voice)"]
    Audit["📁 Tab 4: History & Audit\n(Closed & Verified)"]

    Guest -->|"Submit text / voice / photo / video"| Backend
    Backend -->|"POST /trigger (on state change)"| Agents
    Agents --> Judge

    Judge -->|"Yes (>95% KB match)"| Guest
    Judge -->|"Yes (logged)"| Landlord
    Judge -->|"Missing details"| Guest
    Judge -->|"Needs human / physical fix"| Merge

    Merge -->|"Yes: auto-merge visit"| Field
    Merge -->|"No: Top-3 ranked proposals"| Landlord

    Landlord -->|"Chat / Re-Analyze / Approve Option"| Backend
    Landlord -->|"Private chat & SLA Chaser"| Field
    Field -->|"En Route / In Flat / Blocked / Finish"| Backend
    Backend -->|"If Blocked: escalate to AI"| Agents
    Field -->|"Finish & Close"| Guest
    Guest -->|"Yes, Fixed! (or Landlord Close)"| Audit
    Guest -->|"Still Not Fixed"| Backend
```

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **AI & Multi-Agent Crew** | Google ADK (`google-adk`), Gemini `3.8-flash` (`google-genai`), Tavily Web Search (`tavily-python`) |
| **Voice & Multimodal Media** | **Gradium** real-time STT/TTS (`gradium` + `ffmpeg` WAV transcoding), Google Cloud Storage (`gs://bucket_leito`) |
| **Backend API Gateway** | Python 3.12, FastAPI, Uvicorn, Pydantic v2, SSE progress streaming |
| **Database** | **ClickHouse Cloud** (`clickhouse-connect`, `ReplacingMergeTree` + `MergeTree`, 13 tables) |
| **Landlord Web Dashboard** | React, Vite, TypeScript, Tailwind CSS, TanStack Query (`frontend/web_app/`) |
| **Guest & Field Mobile Apps** | React Native, **Expo SDK 58** (`expo-audio`, `expo-image-picker`, `expo-camera`) (`frontend/guest_app/`, `frontend/field_app/`) |
| **Cloud & Infrastructure** | Google Cloud Run, Artifact Registry, Google Cloud Storage (`bucket_leito`), Docker |
| **CI/CD & Security** | GitHub Actions, **Aikido Security** (`AikidoSec/github-actions-workflow` — SAST, SCA, secrets & container scanning) |

---

## Project Structure

```text
├── agents/                 # Event-driven multi-agent crew (Gemini 3.8 Flash + GCS multimodal)
├── backend/                # FastAPI gateway, state machine, Gradium voice, GCS proxy, ClickHouse client
├── db/                     # ClickHouse schema (schema.sql) & dataset seeder (seed_from_data.py)
├── data/                   # Hackathon JSON snapshots (units, reservations, people, knowledge, emails)
├── frontend/
│   ├── web_app/            # Landlord 4-Tab React Web Dashboard
│   ├── guest_app/          # Guest React Native (Expo) Mobile App (port 8081)
│   └── field_app/          # Field Worker React Native (Expo) Mobile App (port 8082)
├── scripts/deploy_gcp.sh   # Local linux/amd64 Docker build + Artifact Registry + Cloud Run deploy
├── docs/project/           # Detailed architecture, agents, processes, requirements & deployment docs
└── tests/                  # Core unit tests (pytest)
```

---

## Running Locally

### 1. Prerequisites
- Python 3.12+ (with `ffmpeg` installed for Gradium audio transcoding)
- Node.js 20+ & npm
- ClickHouse Cloud instance (or local ClickHouse)
- API keys: `GEMINI_API_KEY`, `GRADIUM_API_KEY`, `TAVILY_API_KEY` (optional)

### 2. Configure Environment Variables
Copy `.env.example` to `.env` in the repository root and fill in your credentials:

```bash
cp .env.example .env
```

Key variables in `.env`:
```env
CLICKHOUSE_HOST=<your-instance>.clickhouse.cloud
CLICKHOUSE_PORT=8443
CLICKHOUSE_USER=default
CLICKHOUSE_PASSWORD=<your-password>
CLICKHOUSE_DATABASE=default
CLICKHOUSE_SECURE=true

GEMINI_API_KEY=<your-gemini-key>
GEMINI_MODEL=gemini-3.8-flash
GRADIUM_API_KEY=<your-gradium-key>
TAVILY_API_KEY=<your-tavily-key>
GCS_MEDIA_BUCKET=bucket_leito
AGENTS_SERVICE_URL=http://localhost:8081
```

### 3. Install Dependencies & Seed ClickHouse
```bash
pip install -r requirements.txt
python db/seed_from_data.py
```

### 4. Start Services Locally

**Option A — Docker Compose (Backend + Agents + Web Dashboard):**
```bash
docker compose up --build
```
- Backend API & Swagger Docs: `http://localhost:8000/docs`
- Landlord Web Dashboard: `http://localhost:5173`

**Option B — Run Directly in Terminals:**
```bash
# Terminal 1: FastAPI Backend (port 8000)
uvicorn backend.app:app --host 0.0.0.0 --port 8000 --reload

# Terminal 2: Event-Driven Agents Worker (port 8081)
PORT=8081 python -m agents.main

# Terminal 3: Landlord Web Dashboard (port 5173)
cd frontend/web_app && npm install && npm run dev
```

### 5. Run the Mobile Apps (Expo Go)
Point `frontend/guest_app/.env` and `frontend/field_app/.env` to your backend URL (use your machine's LAN IP or deployed Cloud Run URL for a physical phone):

```env
EXPO_PUBLIC_API_BASE_URL=http://<YOUR_LAN_IP>:8000
```

```bash
# Guest Mobile App (port 8081)
cd frontend/guest_app && npm install && npx expo start -c

# Field Worker Mobile App (port 8082)
cd frontend/field_app && npm install && npm start
```

### 6. Run Tests
```bash
pytest -q tests/test_core.py
```

---

## Deploying to Google Cloud Run

Deploy all three cloud services (`arbio-backend`, `arbio-agents`, and `arbio-web-app`) using local `linux/amd64` Docker builds + Artifact Registry:

```bash
export PROJECT_ID="<your-gcp-project-id>"
export REGION="europe-west3"
bash scripts/deploy_gcp.sh
```

For full architecture and deployment details, see [`docs/project/ARCHITECTURE.md`](docs/project/ARCHITECTURE.md) and [`docs/project/DEPLOYMENT.md`](docs/project/DEPLOYMENT.md).
