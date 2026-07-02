#!/usr/bin/env bash
# deploy.sh — Janus → Google Cloud
#
# Pre-requisitos:
#   gcloud CLI instalado y autenticado
#   firebase CLI instalado (npm install -g firebase-tools)
#   Variables de entorno exportadas (ver sección CONFIGURAR)
#
# Uso:
#   chmod +x deploy.sh
#   ./deploy.sh
#
# Para primer deploy solamente: ./deploy.sh --setup

set -euo pipefail

# ─── CONFIGURAR ─────────────────────────────────────────────────────────────
PROJECT_ID="janus-prod"                    # tu Google Cloud project ID
REGION="southamerica-east1"               # São Paulo — más cercano a AR
BACKEND_SERVICE="janus-backend"
IMAGE="gcr.io/${PROJECT_ID}/${BACKEND_SERVICE}"
DB_INSTANCE="${PROJECT_ID}:${REGION}:janus-db"
DB_NAME="janus"
DB_USER="janus"

# ─── SETUP (sólo primera vez) ────────────────────────────────────────────────
setup() {
  echo "▶ Habilitando APIs de Google Cloud…"
  gcloud services enable \
    run.googleapis.com \
    sql-component.googleapis.com \
    sqladmin.googleapis.com \
    secretmanager.googleapis.com \
    artifactregistry.googleapis.com \
    cloudbuild.googleapis.com \
    --project="${PROJECT_ID}"

  echo "▶ Creando instancia Cloud SQL (PostgreSQL 16)…"
  gcloud sql instances create janus-db \
    --database-version=POSTGRES_16 \
    --tier=db-f1-micro \
    --region="${REGION}" \
    --project="${PROJECT_ID}"

  echo "▶ Creando base de datos y usuario…"
  gcloud sql databases create "${DB_NAME}" \
    --instance=janus-db \
    --project="${PROJECT_ID}"

  # La password se carga desde Secret Manager
  echo "▶ Creando secrets en Secret Manager…"
  echo -n "${JANUS_DB_PASSWORD}"       | gcloud secrets create janus-db-password --data-file=- --project="${PROJECT_ID}"
  echo -n "${JANUS_GEMINI_API_KEY}"    | gcloud secrets create janus-gemini-key  --data-file=- --project="${PROJECT_ID}"
  echo -n "${JANUS_ADMIN_API_KEY}"     | gcloud secrets create janus-admin-key   --data-file=- --project="${PROJECT_ID}"

  echo "▶ Setup completado."
}

# ─── DEPLOY BACKEND (Cloud Run) ──────────────────────────────────────────────
deploy_backend() {
  echo "▶ Build y push de imagen Docker…"
  gcloud builds submit \
    --tag "${IMAGE}:latest" \
    --project="${PROJECT_ID}" \
    ./backend

  echo "▶ Deploy en Cloud Run…"
  gcloud run deploy "${BACKEND_SERVICE}" \
    --image "${IMAGE}:latest" \
    --platform managed \
    --region "${REGION}" \
    --allow-unauthenticated \
    --port 8080 \
    --min-instances 0 \
    --max-instances 10 \
    --memory 512Mi \
    --cpu 1 \
    --timeout 60 \
    --add-cloudsql-instances "${DB_INSTANCE}" \
    --set-env-vars "JANUS_ENV=production" \
    --set-env-vars "JANUS_LLM_BACKEND=gemini" \
    --set-env-vars "JANUS_GEMINI_MODEL=gemini-1.5-flash" \
    --set-env-vars "JANUS_CASES_DIR=/cases" \
    --set-env-vars "JANUS_DATABASE_URL=postgresql+asyncpg://${DB_USER}:$(gcloud secrets versions access latest --secret=janus-db-password --project=${PROJECT_ID})@/janus?host=/cloudsql/${DB_INSTANCE}" \
    --update-secrets "JANUS_GEMINI_API_KEY=janus-gemini-key:latest" \
    --update-secrets "JANUS_ADMIN_API_KEY=janus-admin-key:latest" \
    --project="${PROJECT_ID}"

  BACKEND_URL=$(gcloud run services describe "${BACKEND_SERVICE}" \
    --platform managed \
    --region "${REGION}" \
    --format "value(status.url)" \
    --project="${PROJECT_ID}")

  echo "✓ Backend desplegado: ${BACKEND_URL}"
  echo "  Health: ${BACKEND_URL}/health"
  echo "  Status: ${BACKEND_URL}/api/v1/status"
}

# ─── DEPLOY FRONTEND (Firebase Hosting) ──────────────────────────────────────
deploy_frontend() {
  BACKEND_URL=$1
  echo "▶ Build del frontend…"

  # Reemplazar la URL del backend en el build
  VITE_API_URL="${BACKEND_URL}" \
    npm run build --prefix ./frontend

  echo "▶ Deploy en Firebase Hosting…"
  firebase deploy --only hosting --project "${PROJECT_ID}"

  echo "✓ Frontend desplegado."
}

# ─── MIGRATIONS ──────────────────────────────────────────────────────────────
run_migrations() {
  echo "▶ Corriendo migraciones Alembic…"
  # Requiere cloud-sql-proxy corriendo localmente:
  # cloud-sql-proxy ${DB_INSTANCE} &
  DATABASE_URL="postgresql+asyncpg://${DB_USER}:${JANUS_DB_PASSWORD}@localhost:5432/${DB_NAME}" \
    alembic upgrade head
  echo "✓ Migraciones aplicadas."
}

# ─── MAIN ────────────────────────────────────────────────────────────────────
case "${1:-deploy}" in
  --setup)
    setup
    ;;
  deploy)
    deploy_backend
    BACKEND_URL=$(gcloud run services describe "${BACKEND_SERVICE}" \
      --platform managed --region "${REGION}" \
      --format "value(status.url)" --project="${PROJECT_ID}")
    deploy_frontend "${BACKEND_URL}"
    ;;
  --backend-only)
    deploy_backend
    ;;
  --frontend-only)
    BACKEND_URL=$(gcloud run services describe "${BACKEND_SERVICE}" \
      --platform managed --region "${REGION}" \
      --format "value(status.url)" --project="${PROJECT_ID}")
    deploy_frontend "${BACKEND_URL}"
    ;;
  --migrate)
    run_migrations
    ;;
  *)
    echo "Uso: ./deploy.sh [--setup | deploy | --backend-only | --frontend-only | --migrate]"
    exit 1
    ;;
esac
