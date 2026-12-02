<#
.SYNOPSIS
    Deploys the Job Scheduler to Google Cloud Run and provisions Cloud SQL PostgreSQL.
.DESCRIPTION
    Automates GCP service enablement, Cloud SQL instance creation, container build,
    and Cloud Run deployment.
#>

param (
    [string]$ProjectId = $(gcloud config get-value project 2>$null),
    [string]$Region = "us-central1",
    [string]$InstanceName = "scheduler-postgres",
    [string]$DbName = "scheduler_db",
    [string]$DbUser = "scheduler_user",
    [string]$ServiceName = "cloud-job-scheduler"
)

if (-not $ProjectId) {
    Write-Error "GCP Project ID not found. Run 'gcloud config set project YOUR_PROJECT_ID' or pass -ProjectId"
    exit 1
}

Write-Host "==================================================" -ForegroundColor Cyan
Write-Host " Deploying Job Scheduler to Google Cloud Run      " -ForegroundColor Cyan
Write-Host " Project: $ProjectId | Region: $Region            " -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan

# 1. Enable APIs
Write-Host "Enabling Google Cloud APIs..." -ForegroundColor Yellow
gcloud services enable `
    run.googleapis.com `
    sqladmin.googleapis.com `
    cloudbuild.googleapis.com `
    secretmanager.googleapis.com `
    --project=$ProjectId

# 2. Check / Create Cloud SQL Instance
$sqlCheck = gcloud sql instances describe $InstanceName --project=$ProjectId 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "Creating Cloud SQL PostgreSQL instance '$InstanceName'..." -ForegroundColor Yellow
    gcloud sql instances create $InstanceName `
        --database-version=POSTGRES_15 `
        --tier=db-f1-micro `
        --region=$Region `
        --project=$ProjectId

    $DbPassword = [System.Web.Security.Membership]::GeneratePassword(16, 2)
    gcloud sql databases create $DbName --instance=$InstanceName --project=$ProjectId
    gcloud sql users create $DbUser --instance=$InstanceName --password=$DbPassword --project=$ProjectId
} else {
    Write-Host "Cloud SQL instance '$InstanceName' already exists." -ForegroundColor Green
    $DbPassword = Read-Host "Enter the PostgreSQL password for $DbUser"
}

$ConnectionName = (gcloud sql instances describe $InstanceName --format="value(connectionName)" --project=$ProjectId).Trim()
Write-Host "Cloud SQL Connection: $ConnectionName" -ForegroundColor Green

# 3. Build container with Cloud Build
$ImageName = "gcr.io/$ProjectId/${ServiceName}:latest"
Write-Host "Building Docker image with Cloud Build..." -ForegroundColor Yellow
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Push-Location $ProjectRoot
try {
    gcloud builds submit --tag $ImageName -f gcp/Dockerfile .
} finally {
    Pop-Location
}

# 4. Deploy to Cloud Run
Write-Host "Deploying service to Cloud Run..." -ForegroundColor Yellow
$DatabaseUrl = "postgresql+psycopg2://${DbUser}:${DbPassword}@/${DbName}?host=/cloudsql/${ConnectionName}"

gcloud run deploy $ServiceName `
    --image=$ImageName `
    --region=$Region `
    --platform="managed" `
    --allow-unauthenticated `
    --add-cloudsql-instances=$ConnectionName `
    --set-env-vars="DATABASE_URL=${DatabaseUrl},APP_ENV=production,PORT=8080" `
    --memory="1Gi" `
    --cpu="1" `
    --project=$ProjectId

Write-Host "==================================================" -ForegroundColor Green
Write-Host " Deployment completed successfully!               " -ForegroundColor Green
$ServiceUrl = (gcloud run services describe $ServiceName --region=$Region --format="value(status.url)").Trim()
Write-Host " Open your Dashboard: $ServiceUrl" -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Green
