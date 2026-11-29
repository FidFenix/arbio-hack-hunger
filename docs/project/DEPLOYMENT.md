# Arbio · Local, GCP Cloud Run & Aikido Security Deployment Guide (`DEPLOYMENT.md`)

This document describes how to run the Arbio POC locally, deploy the `agents/`, `backend/`, and `frontend/` services to **Google Cloud Platform (Cloud Run)** with minimal effort, and enforce automated code & deployment security auditing using **Aikido Security**.

---

## 1. Local Development Setup (`docker-compose.yml`)

### Prerequisites
* Python `3.12+` (or Conda env `saturday`)
* Docker & Docker Compose
* GCP credentials (ADC via `gcloud auth application-default login`) or `GEMINI_API_KEY` for local LLM calls

### 1.1 Environment Variables (`.env`)
```bash
# ClickHouse Cloud (HTTPS port 8443, secure=true)
CLICKHOUSE_HOST=<your-instance>.clickhouse.cloud
CLICKHOUSE_PORT=8443
CLICKHOUSE_USER=default
CLICKHOUSE_PASSWORD=<your-password>
CLICKHOUSE_DATABASE=default
CLICKHOUSE_SECURE=true

# LLM & GCP (Vertex AI via ADC or API key locally)
GOOGLE_CLOUD_PROJECT=arbio-hack-hunger
GOOGLE_CLOUD_LOCATION=europe-west3
GOOGLE_GENAI_USE_VERTEXAI=true
GEMINI_MODEL=gemini-2.5-flash

# Real-Time Voice API (Gradium — STT/TTS for Guest, Landlord & Field Worker)
GRADIUM_API_KEY=gd-your-api-key

# Media Storage (GCS — falls back to local /tmp/uploads if unset in dev)
GCS_MEDIA_BUCKET=arbio-guest-media

# External Specialist Fallback Search (Tavily)
TAVILY_API_KEY=tvly-your-api-key          # Used only when no ClickHouse person is available

# Demo Clock & Polling intervals
SIMULATED_NOW=2026-11-28T09:15:00+01:00   # Matches dataset Saturday (omit in prod for live UTC)
AGENT_POLL_INTERVAL_SEC=2
BORDER_WATCHER_INTERVAL_SEC=15
```

### 1.2 Start Stack & Seed ClickHouse Cloud
```bash
# 1. Runs one-shot `seeder` against ClickHouse Cloud, then starts backend, agents & web_app
docker compose up -d --build

# (Or run the seeder standalone in conda)
conda activate saturday
python db/seed_from_data.py

# 2. Start the React Native (Expo) Guest & Field Worker Mobile Apps (scan QR in Expo Go)
cd frontend/guest_app && npm install && npx expo start
cd frontend/field_app && npm install && npx expo start --port 8082
```

> **Note on Seeded vs. Runtime Tables:** `db/seed_from_data.py` creates all 13 tables in `CLICKHOUSE_DATABASE` on ClickHouse Cloud and populates the 5 snapshot/signal tables (`people_snapshot`, `units_snapshot`, `reservations_snapshot`, `knowledge_base`, `external_signals`). Runtime tables (`cases`, `guest_interactions`, `case_solutions`, `agent_reasoning_traces`, `agent_memory`, `field_dispatches`, `dispatch_messages`, `case_events_log`) start empty and populate automatically as `BorderCaseWatcherAgent` scans signals or guests submit issues.

| Service | Local URL | Framework |
|---|---|---|
| **ClickHouse Cloud** | `https://<your-instance>.clickhouse.cloud:8443` | ClickHouse Cloud (managed) |
| **FastAPI Backend, Gradium Voice & Media Gateway** | `http://localhost:8000/docs` | FastAPI + Uvicorn + Gradium + GCS |
| **Guest Mobile App (Gradium Voice/Video/Photo/Text)** | `exp://localhost:8081` *(Expo Go)* | React Native + Expo (`expo-camera`, `expo-image-picker`, `expo-av`) |
| **Field Worker Mobile App (Jobs + Gradium Voice/Chat)** | `exp://localhost:8082` *(Expo Go)* | React Native + Expo (`expo-av`, `expo-image-picker`) |
| **Supervisor / Landlord Dashboard (4 Tabs)** | `http://localhost:5173/landlord` | React + Vite + Tailwind (`frontend/web_app/`) |

---

## 2. Low-Effort GCP Cloud Run Deployment

### 2.1 One-Command Local-Build Deploy (`scripts/deploy_gcp.sh`)
Hackathon GCP lab accounts often restrict Cloud Build (`gcloud builds submit` → `PERMISSION_DENIED`). [scripts/deploy_gcp.sh](file:///Volumes/hack/projects/arbio-hack-hunger/scripts/deploy_gcp.sh) bypasses Cloud Build by building `linux/amd64` Docker images locally, pushing to Artifact Registry (`europe-west3-docker.pkg.dev/<PROJECT_ID>/arbio/`), and deploying all 3 Cloud Run services in sequence:

```bash
export PROJECT_ID="berlinhack26ber-4267"
export REGION="europe-west3"
bash scripts/deploy_gcp.sh
```

What `scripts/deploy_gcp.sh` configures automatically:
1. **Clean `.env` → Cloud Run YAML conversion:** Strips inline `# ...` comments and excludes local-only keys (`PORT`, `VITE_API_BASE_URL`, `EXPO_PUBLIC_API_BASE_URL`, `GOOGLE_APPLICATION_CREDENTIALS`).
2. **`arbio-backend` (port `8000`):** FastAPI gateway with `ffmpeg` (for transcoding mobile `.m4a` / browser `.webm` → 24kHz mono WAV for **Gradium STT** with `json_config: {"language": lang}`), ClickHouse Cloud (`:8443`, `secure=True`, `database=default`), and **`GCS_MEDIA_BUCKET=bucket_leito`** media upload + `/api/v1/media` browser proxy.
3. **`arbio-agents` (event-driven HTTP service):** Runs **Gemini `3.8-flash`** (`GEMINI_MODEL=gemini-3.8-flash`) with `google-cloud-storage` for `gs://bucket_leito` multimodal analysis. Automatically injects **`AGENTS_SERVICE_URL`** into `arbio-backend` so agents wake **only** on `POST /trigger` conversation state changes.
4. **`arbio-web-app` (port `8080`):** React + Vite Landlord Dashboard built with `--build-arg VITE_API_BASE_URL=$BACKEND_URL`.

### 2.2 Mobile Apps (Local Expo Go)
Point both React Native Expo SDK 58 apps (`frontend/guest_app/.env` and `frontend/field_app/.env`) to the live Cloud Run backend:
```env
EXPO_PUBLIC_API_BASE_URL=https://arbio-backend-a6v3cccskq-ey.a.run.app
```
Start with `unset EXPO_PUBLIC_API_BASE_URL && npx expo start -c` to ensure Metro picks up the latest `.env`.

### 2.3 GitHub Actions CI + Aikido Security (`.github/workflows/ci-aikido.yml`)
- Runs `pytest`, `db/seed_from_data.py --dry-run`, `frontend/web_app` Vite build, and **`AikidoSec/github-actions-workflow@v1.0.13`** (`minimum-severity: 'CRITICAL'`), binding `secrets.AIKIDO_API_CLIENT_KEY` via job-level `env:`.

---

## 3. Code & Deployment Security Auditing with **Aikido Security** *(POC PR Checks → Production CI Gate)*

**Aikido Security** is used as the unified security auditing layer across both **source code** and **GCP cloud deployments** (for the Day-1 POC, connecting the **Aikido GitHub App** gives instant SAST/SCA/secret checks with zero pipeline setup; the Cloud Build hard-blocking gate below is part of **Production Hardening**):

### 3.1 What Aikido Audits
| Audit Surface | Scope in This Repository | Gate Policy |
|---|---|---|
| **SAST (Static Code Analysis)** | Python (`agents/`, `backend/`) & TypeScript (`frontend/web_app/`, `frontend/guest_app/`, `frontend/field_app/`) | Block merge on Critical/High |
| **SCA (Dependency CVEs)** | `requirements.txt`, `agents/pyproject.toml`, and `package.json` across `web_app/`, `guest_app/`, and `field_app/` | Alert + auto-PR upgrades |
| **Secret Scanning** | Commits, `.env` leaks, GCP keys, ClickHouse credentials, door-code/PII exposure | Hard block on push / PR |
| **IaC & Container Scanning** | `agents/Dockerfile`, `docker-compose.yml`, `agents/cloudbuild.yaml`, built Artifact Registry images | Block deploy on Critical CVEs or root container misconfig |
| **GCP Cloud Posture (CSPM)** | Cloud Run IAM roles, overly permissive service accounts, Secret Manager hygiene, ClickHouse network rules | Continuous cloud audit |

### 3.2 CI/CD & Cloud Build Integration
1. **GitHub PR Checks (Pre-Merge):** Connect the repository to the **Aikido GitHub App** so every pull request automatically runs SAST, SCA, secret scanning, and Dockerfile checks with inline PR annotations.
2. **Pre-Deploy Gate in `agents/cloudbuild.yaml` (Local & CI):** Run the Aikido CI check before pushing container images to Artifact Registry and deploying to Cloud Run:

```yaml
# Excerpt from agents/cloudbuild.yaml
steps:
  - name: 'python:3.12-slim'
    id: 'unit-tests'
    entrypoint: 'bash'
    args: ['-c', 'pip install -r agents/requirements.txt pytest && pytest tests/']

  - name: 'gcr.io/cloud-builders/docker'
    id: 'build-image'
    args: ['build', '-t', 'europe-west3-docker.pkg.dev/$PROJECT_ID/arbio/agents:$SHORT_SHA', 'agents/']

  - name: 'aikidosec/aikido-ci-scanner:latest'
    id: 'aikido-security-gate'
    args: ['scan', '--fail-on', 'critical', '--repository', 'arbio-hack-hunger']
    secretEnv: ['AIKIDO_API_KEY']

  - name: 'gcr.io/google.com/cloudsdktool/cloud-sdk'
    id: 'deploy-cloud-run'
    entrypoint: 'gcloud'
    args:
      - 'run'
      - 'deploy'
      - 'arbio-agents'
      - '--image=europe-west3-docker.pkg.dev/$PROJECT_ID/arbio/agents:$SHORT_SHA'
      - '--region=europe-west3'
      - '--min-instances=1'
      - '--no-cpu-throttling'
```

3. **Continuous GCP Cloud Audit:** Connect the GCP project (`arbio-hack-hunger`) to Aikido using a read-only IAM viewer role so Cloud Run services, Artifact Registry images, and IAM bindings are continuously audited post-deployment.
