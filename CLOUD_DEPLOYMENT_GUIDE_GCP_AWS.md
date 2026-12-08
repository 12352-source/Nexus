# Multi-Cloud Enterprise Deployment Guide: GCP & AWS
**NexusOrchestrator Enterprise Automation Platform**
*Production Architecture, Prerequisites, Security, and Step-by-Step Deployment*

---

## Table of Contents
1. [Architectural Overview & Sizing](#1-architectural-overview--sizing)
2. [Google Cloud Platform (GCP) Deployment](#2-google-cloud-platform-gcp-deployment)
   - [2.1 Prerequisites Checklist](#21-gcp-prerequisites-checklist)
   - [2.2 Option A: Containerized Serverless (Cloud Run + Cloud SQL PostgreSQL)](#22-option-a-gcp-cloud-run--cloud-sql)
   - [2.3 Option B: Dedicated Windows Server VM (Google Compute Engine)](#23-option-b-gce-windows-server-vm)
3. [Amazon Web Services (AWS) Deployment](#3-amazon-web-services-aws-deployment)
   - [3.1 Prerequisites Checklist](#31-aws-prerequisites-checklist)
   - [3.2 Option A: Containerized Serverless (AWS ECS Fargate + RDS PostgreSQL)](#32-option-a-aws-ecs-fargate--rds-postgresql)
   - [3.3 Option B: Dedicated Windows Server EC2 Instance](#33-option-b-aws-ec2-windows-server-instance)
4. [Environment Variables & Configuration Matrix](#4-environment-variables--configuration-matrix)
5. [Enterprise Security, Firewalls & SSL/TLS](#5-enterprise-security-firewalls--ssltls)

---

## 1. Architectural Overview & Sizing

The Cloud Job Scheduler is designed with **zero proprietary cloud lock-in**. It runs equally well on GCP, AWS, Azure, or on-premises datacenters.

```
                           ┌──────────────────────────────────────────────┐
                           │            CLIENT / WEB BROWSER              │
                           │   Dashboard, Terminal Logs, API, Help Docs   │
                           └──────────────────────┬───────────────────────┘
                                                  │ HTTPS (443 / 8080)
                         ┌────────────────────────┴────────────────────────┐
                         │                                                 │
                         ▼                                                 ▼
        ┌───────────────────────────────────┐    ┌───────────────────────────────────┐
        │       GOOGLE CLOUD (GCP)          │    │       AMAZON WEB SERVICES (AWS)   │
        ├───────────────────────────────────┤    ├───────────────────────────────────┤
        │ • Cloud Run (Serverless Container)│    │ • ECS Fargate (Serverless Tasks)  │
        │ • GCE Windows VM (Native Windows) │    │ • EC2 Windows Server (Instances)  │
        │ • Cloud SQL (PostgreSQL 16)       │    │ • Amazon RDS (PostgreSQL 16)      │
        │ • Cloud Storage (File Drops)      │    │ • Amazon S3 / EFS (File Drops)    │
        └───────────────────────────────────┘    └───────────────────────────────────┘
```

### Sizing Recommendations
| Workload Scale | Active Jobs | CPU / Memory (App) | Database Sizing |
| :--- | :--- | :--- | :--- |
| **Small / Pilot** | 1 – 25 jobs | 1 vCPU, 2 GB RAM | SQLite (Local) or `db.t4g.micro` (RDS) / `db-f1-micro` (GCP) |
| **Standard Production** | 25 – 150 jobs | 2 vCPU, 4 GB RAM | `db.t4g.small` (RDS) / `db-custom-2-7680` (GCP) |
| **Enterprise / Heavy** | 150+ jobs or high file throughput | 4 vCPU, 8–16 GB RAM | `db.t4g.medium` (Multi-AZ) / High-Availability Cloud SQL |
| **Very Large** (example: 2,000 jobs, 10,000 files/day, ~7.5 TB/month transferred) | 2,000 jobs | 4 vCPU, 16 GB RAM (Windows if jobs use `.bat`, PowerShell 5 or Windows AD sign-in) | PostgreSQL, 2 vCPU / 4 GB, high availability (e.g. `db.t4g.medium` Multi-AZ). Plan to prune or archive run history (10,000+ rows a day) |

> The sizes above are starting points, not tested limits. Before committing, run a pilot with your real queue concurrency and watch CPU, memory and disk.

### 1.1 Run exactly ONE instance (it does not scale out)

The scheduler fires cron schedules and folder watches from inside the app process, and the job "claim" step is in-process too. There is no leader election and no shared database lock. **If two copies run against the same database, every schedule and every file arrival fires twice.**

| Goal | What to do |
| :--- | :--- |
| Survive a server failure | One instance in an auto-recovery group of size 1 (ASG min = max = 1, or ECS `--desired-count 1`, or Cloud Run `--min-instances 1 --max-instances 1`), with PostgreSQL (not SQLite). A replacement starts itself and reuses the same database. |
| Handle heavy load | Scale **up** (bigger instance), or send heavy jobs to remote workers (`remote_ssh`, `remote_winrm`, `remote_agent`). The scheduler stays small; workers can scale. |
| Real horizontal scale | Not supported today. It needs code changes (a database-backed leader lock or job-claim queue, plus shared file storage). |

Also: watched folders, uploads and job scripts live on the instance's disk. A second instance would not see them unless they sit on shared storage.

### 1.2 Estimated monthly cost (list prices, US region; verify with the AWS / GCP pricing calculators and Nelnet's discount)

Assumes the "Very Large" row above, 7.5 TB/month moved, Windows server, public IP (no NAT gateway).

| Item | AWS | GCP |
| :--- | :--- | :--- |
| Windows server, 4 vCPU / 16 GB | ~$170–280 | ~$200–280 |
| PostgreSQL, single zone | ~$50–60 | ~$60–80 |
| PostgreSQL, high availability | ~$100–120 | ~$120–160 |
| Disk, 500 GB–1 TB (files deleted after transfer) | ~$40–80 | ~$40–100 |
| Backups, logs, monitoring | ~$30–50 | ~$30–50 |
| Outbound transfer, 3.75 TB (half of volume) | ~$340 | ~$450 |
| Outbound transfer, 7.5 TB (all of volume) | ~$675 | ~$900 |
| **Typical total** | **~$650–1,200** | **~$800–1,500** |

Inbound transfer is free on both clouds. Outbound transfer is the largest line, not compute. Files kept on the server add about 7.5 TB per month; put retained files in S3 / Cloud Storage instead of disk.

What moves the number:
1. **NAT gateway** (see warning below).
2. **VPN / Direct Connect / Cloud Interconnect** to partners: different transfer rate plus a port or tunnel fee.
3. **High availability** roughly doubles the database line.
4. **Windows licensing** roughly doubles compute versus Linux (about $100–140/month saved by Linux, but `.bat` and Windows AD sign-in are lost).
5. **Reserved / committed pricing** can cut compute and database lines by 30–60%.

### 1.3 WARNING: NAT gateway charges on file transfer

If the server sits in a **private subnet behind a NAT gateway** (AWS NAT Gateway, GCP Cloud NAT), every GB of SFTP traffic in **either direction** is billed about **$0.045/GB** on top of the gateway's hourly fee (~$33/month on AWS). At 7.5 TB/month that is roughly **$340 extra per month**.

Options:
- Put the server on an Elastic IP / static external IP in a locked-down public subnet (security group allows only the web port from your network, SFTP outbound only). Partners usually need a fixed IP to whitelist anyway. Requires your security team's approval.
- Use VPC endpoints (S3) or Private Google Access for cloud-storage traffic so it skips the NAT.
- Route partner traffic over VPN / Direct Connect where the partner is on your private network.

---

## 2. Google Cloud Platform (GCP) Deployment

### 2.1 GCP Prerequisites Checklist
Prior to deploying on GCP, verify that the following resources exist and are configured:

1. **GCP Account & Billing Project:**
   - Active Google Cloud Billing Account.
   - Dedicated Project ID (e.g., `company-jobscheduler-prod`).
2. **IAM Permissions (Deployer Identity):**
   - The deployer user or CI/CD Service Account requires:
     - `roles/run.admin` (Cloud Run Administrator)
     - `roles/cloudsql.admin` (Cloud SQL Administrator)
     - `roles/artifactregistry.admin` or `roles/storage.admin` (Container image storage)
     - `roles/iam.serviceAccountUser` (Act as runtime service account)
     - `roles/compute.instanceAdmin.v1` (If deploying GCE Windows VM)
3. **Local CLI Tools Installed:**
   - **Google Cloud SDK (`gcloud` CLI):** Verify with `gcloud version`
   - **Docker:** (Optional if using Cloud Build; required for local container builds)
4. **Enable Required Google Cloud APIs:**
   Run the following command in PowerShell or Bash:
   ```bash
   gcloud services enable \
     run.googleapis.com \
     sqladmin.googleapis.com \
     artifactregistry.googleapis.com \
     cloudbuild.googleapis.com \
     compute.googleapis.com
   ```

---

### 2.2 Option A: GCP Cloud Run + Cloud SQL (Containerized Serverless)
*Best for: PowerShell Core (`pwsh`), Python scripts and automated HTTPS. Keep it at exactly one instance (see section 1.1); the scheduler does not scale out.*

#### Step 1: Create the Cloud SQL PostgreSQL Database
```bash
# Set project and region variables
PROJECT_ID="company-jobscheduler-prod"
REGION="us-central1"
INSTANCE_NAME="scheduler-postgres-prod"
DB_PASSWORD="YourSecurePassword123!"

gcloud config set project $PROJECT_ID

# Create PostgreSQL 16 instance
gcloud sql instances create $INSTANCE_NAME \
  --database-version=POSTGRES_16 \
  --tier=db-custom-2-7680 \
  --region=$REGION \
  --root-password=$DB_PASSWORD

# Create database and application user
gcloud sql databases create scheduler_db --instance=$INSTANCE_NAME
gcloud sql users create scheduler_app --instance=$INSTANCE_NAME --password=$DB_PASSWORD
```

#### Step 2: Build and Push the Container Image via Cloud Build
The repository includes a ready-to-use Dockerfile with **Python 3.13** and official **Microsoft PowerShell Core (pwsh)**:
```bash
# Create Artifact Registry repository
gcloud artifacts repositories create scheduler-repo \
  --repository-format=docker \
  --location=$REGION \
  --description="Job Scheduler Docker Repository"

# Submit build to Google Cloud Build using repository Dockerfile
gcloud builds submit \
  --tag ${REGION}-docker.pkg.dev/${PROJECT_ID}/scheduler-repo/jobscheduler:latest \
  -f gcp/Dockerfile .
```

#### Step 3: Deploy to Cloud Run with Cloud SQL Connection
```bash
# Retrieve Cloud SQL instance connection name (PROJECT_ID:REGION:INSTANCE_NAME)
INSTANCE_CONN=$(gcloud sql instances describe $INSTANCE_NAME --format="value(connectionName)")

# Deploy Cloud Run service
gcloud run deploy jobscheduler-app \
  --image ${REGION}-docker.pkg.dev/${PROJECT_ID}/scheduler-repo/jobscheduler:latest \
  --region $REGION \
  --platform managed \
  --allow-unauthenticated \
  --port 8080 \
  --cpu 2 \
  --memory 4Gi \
  --min-instances 1 \
  --max-instances 1 \
  --add-cloudsql-instances $INSTANCE_CONN \
  --set-env-vars "APP_NAME=Cloud Job Scheduler,APP_ENV=production,DATABASE_URL=postgresql+psycopg2://scheduler_app:${DB_PASSWORD}@/scheduler_db?host=/cloudsql/${INSTANCE_CONN}"
```
*Note: Setting `--min-instances 1` and `--max-instances 1` ensures the scheduler process runs continuously and avoids duplicate cron dispatch.*

---

### 2.3 Option B: GCE Windows Server VM
*Best for: Legacy Windows Batch (`.bat`), native `cmd.exe`, or scripts accessing Windows Active Directory drives.*

#### Step 1: Launch Windows Server 2022 Instance
```powershell
gcloud compute instances create scheduler-win-vm `
  --project="company-jobscheduler-prod" `
  --zone="us-central1-a" `
  --machine-type="e2-standard-4" `
  --image-family="windows-2022" `
  --image-project="windows-cloud" `
  --boot-disk-size="100GB" `
  --boot-disk-type="pd-ssd" `
  --tags="http-server,https-server,scheduler-node"
```

#### Step 2: Initialize VM via Windows Remote Desktop (RDP)
1. Generate Windows Administrator credentials:
   ```powershell
   gcloud compute reset-windows-password scheduler-win-vm --zone="us-central1-a"
   ```
2. Log in via RDP, open administrative PowerShell, and execute the automated bootstrap script:
   ```powershell
   # Automated Windows Bootstrap (installs Python, git, creates firewall rule)
   Invoke-WebRequest -Uri "https://raw.githubusercontent.com/.../gcp/windows-bootstrap.ps1" -OutFile "bootstrap.ps1"
   .\bootstrap.ps1
   ```
3. Register the scheduler as an automatic reboot Windows Service using the included script:
   ```powershell
   .\setup_windows_startup.ps1
   ```

---

## 3. Amazon Web Services (AWS) Deployment

### 3.1 AWS Prerequisites Checklist
Prior to deploying on AWS, verify that the following resources exist and are configured:

1. **AWS Account & IAM Permissions:**
   - Active AWS Account with administrative or power-user credentials.
   - The deployer IAM identity requires permissions for:
     - `AmazonEC2ContainerRegistryFullAccess` (AWS ECR repository creation & image push)
     - `AmazonECS_FullAccess` (ECS Clusters, Task Definitions & Services)
     - `AmazonRDSFullAccess` (RDS PostgreSQL instance creation)
     - `AmazonEC2FullAccess` (VPC, Security Groups, EC2 instances)
     - `iam:PassRole` (Allow ECS task execution role assignment)
2. **Local CLI Tools Installed:**
   - **AWS CLI (v2):** Verify with `aws --version`
   - **Docker Desktop / Docker CLI:** Required to tag and push the container image to ECR.
3. **AWS CLI Authentication:**
   Configure your CLI credentials:
   ```bash
   aws configure
   # Enter: AWS Access Key ID, Secret Access Key, Default region (e.g., us-east-1), output (json)
   ```
4. **VPC & Networking Infrastructure:**
   - Default VPC or Custom VPC with at least two public/private subnets across different Availability Zones.
   - A Security Group allowing inbound HTTP/HTTPS traffic (port 80, 443, or 8080).

---

### 3.2 Option A: AWS ECS Fargate + RDS PostgreSQL (Containerized Serverless)
*Best for: Turnkey high-availability container deployment with fully managed database.*

#### Step 1: Create AWS RDS PostgreSQL Database
```bash
AWS_REGION="us-east-1"
DB_PASS="YourSecureAWSPassword123!"

# Create DB subnet group and security group allowing port 5432
aws rds create-db-instance \
  --db-instance-identifier scheduler-rds-prod \
  --db-instance-class db.t4g.small \
  --engine postgres \
  --engine-version 16.1 \
  --allocated-storage 20 \
  --master-username scheduler_admin \
  --master-user-password $DB_PASS \
  --db-name scheduler_db \
  --backup-retention-period 7 \
  --publicly-accessible \
  --region $AWS_REGION
```
*(Retrieve the RDS Endpoint hostname from the AWS Console or via `aws rds describe-db-instances`).*

#### Step 2: Create ECR Repository and Push Docker Image
```bash
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
ECR_URI="${ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/jobscheduler"

# 1. Create ECR repository
aws ecr create-repository \
  --repository-name jobscheduler \
  --region $AWS_REGION

# 2. Authenticate Docker with AWS ECR
aws ecr get-login-password --region $AWS_REGION | docker login --username AWS --password-stdin $ECR_URI

# 3. Build container using repository Dockerfile (includes Python 3.13 + PowerShell pwsh)
docker build -t jobscheduler:latest -f gcp/Dockerfile .

# 4. Tag and push to ECR
docker tag jobscheduler:latest ${ECR_URI}:latest
docker push ${ECR_URI}:latest
```

#### Step 3: Register ECS Task Definition
Create a file named `ecs-task-def.json`:
```json
{
  "family": "jobscheduler-task",
  "networkMode": "awsvpc",
  "requiresCompatibilities": ["FARGATE"],
  "cpu": "1024",
  "memory": "2048",
  "executionRoleArn": "arn:aws:iam::<ACCOUNT_ID>:role/ecsTaskExecutionRole",
  "containerDefinitions": [
    {
      "name": "jobscheduler",
      "image": "<ACCOUNT_ID>.dkr.ecr.us-east-1.amazonaws.com/jobscheduler:latest",
      "essential": true,
      "portMappings": [
        {
          "containerPort": 8080,
          "hostPort": 8080,
          "protocol": "tcp"
        }
      ],
      "environment": [
        {"name": "APP_NAME", "value": "Cloud Job Scheduler"},
        {"name": "APP_ENV", "value": "production"},
        {"name": "PORT", "value": "8080"},
        {"name": "SCHEDULER_CHECK_INTERVAL_SECONDS", "value": "5"},
        {"name": "DATABASE_URL", "value": "postgresql+psycopg2://scheduler_admin:<DB_PASS>@<RDS_ENDPOINT>:5432/scheduler_db"}
      ],
      "logConfiguration": {
        "logDriver": "awslogs",
        "options": {
          "awslogs-group": "/ecs/jobscheduler",
          "awslogs-region": "us-east-1",
          "awslogs-stream-prefix": "ecs"
        }
      }
    }
  ]
}
```
Register and launch:
```bash
aws logs create-log-group --log-group-name /ecs/jobscheduler --region $AWS_REGION
aws ecs register-task-definition --cli-input-json file://ecs-task-def.json --region $AWS_REGION

# Create ECS Cluster
aws ecs create-cluster --cluster-name jobscheduler-cluster --region $AWS_REGION

# Deploy Single-Task Service (avoids duplicate cron workers)
aws ecs create-service \
  --cluster jobscheduler-cluster \
  --service-name jobscheduler-service \
  --task-definition jobscheduler-task \
  --desired-count 1 \
  --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[<SUBNET_ID>],securityGroups=[<SECURITY_GROUP_ID>],assignPublicIp=ENABLED}" \
  --region $AWS_REGION
```

---

### 3.3 Option B: AWS EC2 Windows Server Instance
*Best for: Native Windows CMD scripts, Active Directory integration, and SMB network shares.*

#### Step 1: Launch EC2 Windows Server 2022 Instance
```bash
aws ec2 run-instances \
  --image-id resolve:ssm:/aws/service/ami-windows-latest/Windows_Server-2022-English-Full-Base \
  --instance-type t3.xlarge \
  --key-name "YourKeyPairName" \
  --security-group-ids "<SECURITY_GROUP_ID>" \
  --subnet-id "<SUBNET_ID>" \
  --block-device-mappings "[{\"DeviceName\":\"/dev/sda1\",\"Ebs\":{\"VolumeSize\":100,\"VolumeType\":\"gp3\"}}]" \
  --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=JobScheduler-WinServer}]" \
  --region $AWS_REGION
```

#### Step 2: Configure EC2 Instance via Remote Desktop (RDP)
1. Retrieve decrypted Windows Administrator password:
   ```bash
   aws ec2 get-password-data --instance-id <INSTANCE_ID> --priv-launch-key YourKeyPair.pem
   ```
2. Log into the instance via Windows RDP.
3. Open Administrative PowerShell and run the setup sequence:
   ```powershell
   # 1. Clone or copy JobScheduler directory to C:\JobScheduler
   git clone https://github.com/your-org/JobScheduler.git C:\JobScheduler
   cd C:\JobScheduler

   # 2. Setup virtual environment & requirements
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt

   # 3. Configure .env with AWS RDS database URL
   Copy-Item .env.example .env
   # Update DATABASE_URL=postgresql+psycopg2://scheduler_admin:pass@rds-endpoint:5432/scheduler_db

   # 4. Install automatic startup service / boot task on Windows Server
   .\install_windows_server.ps1
   ```

---

## 4. On-Premises / Dedicated Windows Server Installation (2019 / 2022 / 2025)

*(For the complete dedicated Windows Server manual, also see [`WINDOWS_SERVER_INSTALLATION_GUIDE.md`](WINDOWS_SERVER_INSTALLATION_GUIDE.md)).*

### 4.1 Windows Server Prerequisites Checklist
1. **Host OS & Access:** Windows Server 2019, 2022, or 2025 (64-bit, 2–4+ vCPU, 4–8+ GB RAM) with local Administrator rights.
2. **Required Runtimes:**
   - **Python 3.11 – 3.13 (64-bit)** installed system-wide (`C:\Program Files\Python313`) on system `PATH`.
   - **Windows PowerShell 5.1** (built-in) and/or **PowerShell 7 (`pwsh`)**.
   - **WinSCP** (`C:\Program Files (x86)\WinSCP\`) for internal self-service FTP/FTPS/SFTP polling jobs.
   - **NSSM (`nssm.exe`)** *(recommended)* for native `services.msc` registration and automatic crash recovery.
3. **Active Directory Service Account (`CORP\svc_nexus_orch`):**
   - Granted **Log on as a service** (`SeServiceLogonRight`) and **Log on as a batch job** in `secpol.msc`.
   - Granted **Modify** NTFS/SMB permissions on `C:\NexusOrchestrator` and watched corporate UNC paths (`\\fileserver\incoming`).
4. **Database & Firewall:**
   - PostgreSQL 15/16+ (`scheduler_db`) or standalone local SQLite (`scheduler.db`).
   - Inbound TCP `8080` (or `443` via IIS Reverse Proxy with SSL); Outbound TCP `5432` (Postgres), `21`/`22` (FTP/SFTP), `5985`/`5986` (WinRM).

### 4.2 Turnkey Windows Server Installation Steps
```powershell
# 1. Clone or extract repository to C:\NexusOrchestrator (Run in Elevated PowerShell)
git clone git@gitlab.com:nelnet-group3/nexus-orchestrator.git C:\NexusOrchestrator
cd C:\NexusOrchestrator

# 2. Run automated installer (builds .venv, generates 256-bit Fernet key, opens firewall & registers service)
.\install_windows_server.ps1 -Port 8080 -DatabaseUrl "postgresql+psycopg2://scheduler_app:Pass!@pg-host:5432/scheduler_db"

# 3. Verify health
Invoke-RestMethod -Uri "http://localhost:8080/health"
```

---

## 5. Environment Variables & Configuration Matrix

Both GCP and AWS deployments share identical configuration parameters:

| Variable | Description | GCP Example | AWS Example |
| :--- | :--- | :--- | :--- |
| `APP_NAME` | Display name in header and logs | `Cloud Job Scheduler` | `Cloud Job Scheduler` |
| `APP_ENV` | Environment mode (`production` / `development`) | `production` | `production` |
| `HOST` | Bind address | `0.0.0.0` | `0.0.0.0` |
| `PORT` | Listening port | `8080` (Standard for Cloud Run) | `8080` |
| `DATABASE_URL` | PostgreSQL connection string | `postgresql+psycopg2://user:pw@/db?host=/cloudsql/CONN` | `postgresql+psycopg2://user:pw@rds-host:5432/db` |
| `POWERSHELL_PATH` | Path to PowerShell executable | `/usr/bin/pwsh` (Linux) | `powershell.exe` (Windows) or `pwsh` |
| `SCHEDULER_CHECK_INTERVAL_SECONDS` | Loop cadence in seconds | `5` | `5` |
| `MAX_CONCURRENT_JOBS` | Maximum parallel subprocesses | `10` | `10` |
| `DEFAULT_JOB_TIMEOUT_SECONDS` | Default runaway process killer | `3600` | `3600` |

---

## 5. Enterprise Security, Firewalls & SSL/TLS

1. **SSL / TLS Termination:**
   - **GCP:** Cloud Run provides automatic free Google-managed SSL certificates for custom domains (`scheduler.yourcompany.com`).
   - **AWS:** Attach an **Application Load Balancer (ALB)** with an AWS Certificate Manager (ACM) free SSL certificate routing traffic to ECS or EC2.
2. **Database Isolation:**
   - Always place AWS RDS and GCP Cloud SQL in private subnets with private IP peering.
   - For GCP Cloud Run, use the Cloud SQL Auth Proxy socket (`/cloudsql/INSTANCE_NAME`), which encrypts traffic automatically without exposing public IPs.
   - For AWS, configure Security Group rules so port `5432` is only accessible from the ECS Fargate Security Group or EC2 subnet.
3. **IAM Least Privilege:**
   - Never use root database accounts in production.
   - Restrict application service accounts to only read/write `scheduler_db`.
