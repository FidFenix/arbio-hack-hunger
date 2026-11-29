#!/usr/bin/env bash
# Deploy Arbio (backend, agents, web_app) to GCP Cloud Run using local Docker build + push
# (Avoids Cloud Build permissions often restricted in hackathon GCP lab accounts.)
# Usage:
#   export PROJECT_ID="berlinhack26ber-4267"
#   export REGION="europe-west3"
#   bash scripts/deploy_gcp.sh
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?Set PROJECT_ID first (e.g. export PROJECT_ID=berlinhack26ber-4267)}"
REGION="${REGION:-europe-west3}"
REPO="arbio"

echo "==> Configuring GCP project: $PROJECT_ID ($REGION)"
gcloud config set project "$PROJECT_ID"
gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet

# Try enabling APIs (ignore if already enabled or restricted in hackathon lab)
gcloud services enable run.googleapis.com artifactregistry.googleapis.com 2>/dev/null || true

# Create Artifact Registry repo if missing
gcloud artifacts repositories describe "$REPO" --location="$REGION" >/dev/null 2>&1 || \
  gcloud artifacts repositories create "$REPO" --repository-format=docker --location="$REGION"

IMAGE_BASE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}"

# Convert local .env into a temporary YAML env file for Cloud Run
ENV_YAML="/tmp/arbio-cloudrun-env.yaml"
python3 - <<'PYEOF'
from pathlib import Path
lines = []
for raw in Path(".env").read_text().splitlines():
    s = raw.strip()
    if not s or s.startswith("#") or "=" not in s:
        continue
    k, v = s.split("=", 1)
    k = k.strip()
    v = v.strip()
    if v and v[0] in ('"', "'") and v[-1] == v[0]:
        v = v[1:-1]
    elif " #" in v:
        v = v.split(" #", 1)[0].strip()
    if k in {"PORT", "VITE_API_BASE_URL", "EXPO_PUBLIC_API_BASE_URL", "GOOGLE_APPLICATION_CREDENTIALS"}:
        continue
    v_escaped = v.replace("\\", "\\\\").replace('"', '\\"')
    lines.append(f'{k}: "{v_escaped}"')
Path("/tmp/arbio-cloudrun-env.yaml").write_text("\n".join(lines) + "\n")
PYEOF

echo "==> 1/3 Building locally (linux/amd64) & deploying arbio-backend..."
docker build --platform linux/amd64 -f backend/Dockerfile -t "${IMAGE_BASE}/backend:latest" .
docker push "${IMAGE_BASE}/backend:latest"
gcloud run deploy arbio-backend \
  --image "${IMAGE_BASE}/backend:latest" \
  --region "$REGION" \
  --allow-unauthenticated \
  --port 8000 \
  --env-vars-file "$ENV_YAML"

BACKEND_URL=$(gcloud run services describe arbio-backend --region "$REGION" --format='value(status.url)')
echo "    Backend live at: $BACKEND_URL"

echo "==> 2/3 Building locally (linux/amd64) & deploying arbio-agents (event-driven)..."
docker build --platform linux/amd64 -t "${IMAGE_BASE}/agents:latest" agents/
docker push "${IMAGE_BASE}/agents:latest"
gcloud run deploy arbio-agents \
  --image "${IMAGE_BASE}/agents:latest" \
  --region "$REGION" \
  --allow-unauthenticated \
  --env-vars-file "$ENV_YAML"

AGENTS_URL=$(gcloud run services describe arbio-agents --region "$REGION" --format='value(status.url)')
echo "    Agents trigger endpoint: $AGENTS_URL/trigger"
gcloud run services update arbio-backend \
  --region "$REGION" \
  --update-env-vars "AGENTS_SERVICE_URL=${AGENTS_URL}" >/dev/null

echo "==> 3/3 Building locally (linux/amd64) & deploying arbio-web-app..."
docker build --platform linux/amd64 \
  --build-arg "VITE_API_BASE_URL=${BACKEND_URL}" \
  -t "${IMAGE_BASE}/web-app:latest" \
  frontend/web_app/
docker push "${IMAGE_BASE}/web-app:latest"
gcloud run deploy arbio-web-app \
  --image "${IMAGE_BASE}/web-app:latest" \
  --region "$REGION" \
  --allow-unauthenticated \
  --port 8080

WEB_URL=$(gcloud run services describe arbio-web-app --region "$REGION" --format='value(status.url)')
rm -f "$ENV_YAML"

echo ""
echo "=========================================="
echo "Deployment complete!"
echo "  Backend API:         $BACKEND_URL/docs"
echo "  Landlord Dashboard:  $WEB_URL"
echo ""
echo "Next: Put this in frontend/guest_app/.env and frontend/field_app/.env:"
echo "  EXPO_PUBLIC_API_BASE_URL=$BACKEND_URL"
echo "=========================================="
