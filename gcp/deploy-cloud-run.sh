#!/usr/bin/env bash
# ==============================================================================
# Deploy Job Scheduler to Google Cloud Run with Cloud SQL (PostgreSQL)
# ==============================================================================
set -e

# Configuration
PROJECT_ID=${GCP_PROJECT_ID:-$(gcloud config get-value project)}
REGION=${GCP_REGION:-"us-central1"}
INSTANCE_NAME="scheduler-postgres"
DB_NAME="scheduler_db"
DB_USER="scheduler_user"
SERVICE_NAME="cloud-job-scheduler"
IMAGE_NAME="gcr.io/${PROJECT_ID}/${SERVICE_NAME}:latest"

echo "=== Deploying Job Scheduler to Google Cloud ==="
echo "Project ID : ${PROJECT_ID}"
echo "Region     : ${REGION}"

# 1. Enable required GCP APIs
echo "Enabling GCP APIs..."
gcloud services enable \
    run.googleapis.com \
    sqladmin.googleapis.com \
    cloudbuild.googleapis.com \
    secretmanager.googleapis.com \
    --project="${PROJECT_ID}"

# 2. Check or create Cloud SQL PostgreSQL instance
if ! gcloud sql instances describe "${INSTANCE_NAME}" --project="${PROJECT_ID}" &>/dev/null; then
    echo "Creating Cloud SQL PostgreSQL instance (${INSTANCE_NAME})..."
    gcloud sql instances create "${INSTANCE_NAME}" \
        --database-version=POSTGRES_15 \
        --tier=db-f1-micro \
        --region="${REGION}" \
        --project="${PROJECT_ID}"

    # Generate random DB password
    DB_PASSWORD=$(openssl rand -base64 16)
    
    # Create Database & User
    gcloud sql databases create "${DB_NAME}" --instance="${INSTANCE_NAME}" --project="${PROJECT_ID}"
    gcloud sql users create "${DB_USER}" --instance="${INSTANCE_NAME}" --password="${DB_PASSWORD}" --project="${PROJECT_ID}"
    
    echo "Saving database password to Google Secret Manager..."
    echo -n "${DB_PASSWORD}" | gcloud secrets create scheduler-db-password --data-file=- --project="${PROJECT_ID}"
else
    echo "Cloud SQL instance ${INSTANCE_NAME} exists."
fi

# Retrieve Cloud SQL Connection Name
INSTANCE_CONNECTION_NAME=$(gcloud sql instances describe "${INSTANCE_NAME}" --format="value(connectionName)" --project="${PROJECT_ID}")
echo "Cloud SQL Connection: ${INSTANCE_CONNECTION_NAME}"

# 3. Build container image using Cloud Build
echo "Building container image with Google Cloud Build..."
cd "$(dirname "$0")/.."
gcloud builds submit --tag "${IMAGE_NAME}" -f gcp/Dockerfile .

# 4. Deploy to Google Cloud Run
echo "Deploying to Cloud Run..."
DATABASE_URL="postgresql+psycopg2://${DB_USER}:${DB_PASSWORD}@/${DB_NAME}?host=/cloudsql/${INSTANCE_CONNECTION_NAME}"

gcloud run deploy "${SERVICE_NAME}" \
    --image="${IMAGE_NAME}" \
    --region="${REGION}" \
    --platform="managed" \
    --allow-unauthenticated \
    --add-cloudsql-instances="${INSTANCE_CONNECTION_NAME}" \
    --set-env-vars="DATABASE_URL=${DATABASE_URL},APP_ENV=production,PORT=8080" \
    --memory="1Gi" \
    --cpu="1" \
    --project="${PROJECT_ID}"

echo "=== Deployment Succeeded! ==="
gcloud run services describe "${SERVICE_NAME}" --region="${REGION}" --format="value(status.url)"
