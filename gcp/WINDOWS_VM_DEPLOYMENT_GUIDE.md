# Option B: Google Compute Engine Windows VM + Cloud SQL PostgreSQL

This guide explains how to deploy and operate the **Cloud Job Scheduler** on a **Google Compute Engine (GCE) Windows Server 2022 VM** connected to **Google Cloud SQL for PostgreSQL**.

---

## Why Option B?

Option B is the ideal architecture when you need:
1. **100% Native Windows Batch Execution**: Your `.bat` or `.cmd` scripts invoke native Windows tools (`cmd.exe`, `robocopy`, `net use`, mapped network shares, active directory commands).
2. **Windows PowerShell (`powershell.exe`) & PowerShell Core (`pwsh`)**: Access to Windows-specific PowerShell cmdlets (WMI, CIM, COM, Registry, Windows Event Logs).
3. **Persistent Python 3.13 Runtime**: Fast, unbuffered Python script execution.
4. **Reliable Cloud SQL Connectivity**: High-speed, encrypted tunneling to Cloud SQL PostgreSQL via the Google Cloud SQL Auth Proxy.

---

## Architecture Diagram

```
┌───────────────────────────────────────────────────────────────────────────┐
│ Google Cloud Platform (GCP)                                               │
│                                                                           │
│  [User / Web Browser]                                                     │
│            │  (HTTP / Port 8080)                                          │
│            ▼                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │ Compute Engine Windows Server 2022 VM                               │  │
│  │                                                                     │  │
│  │  ┌───────────────────────────────────────────────────────────────┐  │  │
│  │  │ CloudJobScheduler (Windows Scheduled Task / Port 8080)        │  │  │
│  │  │  - FastAPI Web Dashboard & REST API                           │  │  │
│  │  │  - Multi-Script Engine:                                       │  │  │
│  │  │     * powershell.exe / pwsh (PowerShell scripts)              │  │  │
│  │  │     * cmd.exe (Batch .bat scripts)                            │  │  │
│  │  │     * python.exe (Python scripts)                             │  │  │
│  │  └───────────────────────────┬───────────────────────────────────┘  │  │
│  │                              │ localhost:5432                       │  │
│  │  ┌───────────────────────────▼───────────────────────────────────┐  │  │
│  │  │ Google Cloud SQL Auth Proxy (Windows Background Task)         │  │  │
│  │  │  - Secure, encrypted mTLS tunnel using VM's IAM identity     │  │  │
│  │  └───────────────────────────┬───────────────────────────────────┘  │  │
│  └──────────────────────────────┼──────────────────────────────────────┘  │
│                                 │ Encrypted Cloud SQL Protocol            │
│                                 ▼                                         │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │ Google Cloud SQL (PostgreSQL 15 / 16)                               │  │
│  │  - Database: scheduler_db                                           │  │
│  │  - Tables: jobs, job_runs                                           │  │
│  │  - Automated backups, high availability                             │  │
│  └─────────────────────────────────────────────────────────────────────┘  │
└───────────────────────────────────────────────────────────────────────────┘
```

---

## 1-Click Automated Deployment

From your local machine or Google Cloud SDK shell:

```powershell
cd C:\neldevsrc\AntiGravity\JobScheduler
.\gcp\deploy-gce-windows.ps1 -ProjectId "YOUR_GCP_PROJECT_ID" -Zone "us-central1-a"
```

### What the Script Automatically Does:
1. **Enables APIs**: `compute.googleapis.com`, `sqladmin.googleapis.com`, and `storage.googleapis.com`.
2. **Provisions Cloud SQL**: Checks for or creates a managed PostgreSQL instance (`scheduler-postgres`), database (`scheduler_db`), and credentials.
3. **Packages Code**: Bundles `app/`, `scripts/`, `requirements.txt`, and `run.py` into a deployment package.
4. **Provisions Windows VM**: Launches a Windows Server 2022 Datacenter VM with Cloud SQL IAM scopes.
5. **Auto-Bootstraps VM via GCP Metadata**:
   - Downloads and silently installs **Python 3.13**.
   - Downloads and starts the official **Google Cloud SQL Auth Proxy**.
   - Creates the Python virtual environment and installs dependencies.
   - Configures `.env` with PostgreSQL connection settings.
   - Registers and starts **CloudJobScheduler** as a resilient `SYSTEM`-level Windows Scheduled Task (starts on boot, restarts if failed).
   - Opens port `8080` in both the Windows Defender Firewall and the GCP VPC network.

---

## Monitoring & Verifying the Deployment

### 1. View Bootstrap Logs on VM
To inspect the bootstrap process while the VM is starting:
```powershell
gcloud compute instances get-serial-port-output jobscheduler-win-server --port=1 --zone="us-central1-a"
```

### 2. Access the Web Dashboard
Once the VM completes setup (typically 2-3 minutes after creation), open:
```
http://<VM_EXTERNAL_IP>:8080
```
- Real-time job dashboard with dark aesthetic.
- Displays database connection: `PostgreSQL`.
- Status: `Engine Active`.
- Interactive OpenAPI Docs at: `http://<VM_EXTERNAL_IP>:8080/docs`.

---

## Managing the Service on the VM (RDP or Remote PowerShell)

If you ever need to connect directly to the Windows VM:

### Connect via RDP:
```powershell
# Set Windows password
gcloud compute reset-windows-password jobscheduler-win-server --zone="us-central1-a"
```
Connect using Microsoft Remote Desktop to the VM's External IP.

### Inspecting Running Tasks in PowerShell:
Inside the Windows VM PowerShell:

```powershell
# Check status of the Scheduler and Proxy tasks
Get-ScheduledTask -TaskName "CloudJobScheduler", "CloudSQLProxy"

# View live bootstrap transcript log
Get-Content C:\bootstrap.log -Tail 50

# Restart the Job Scheduler task
Restart-ScheduledTask -TaskName "CloudJobScheduler"

# Stop or Start manually
Stop-ScheduledTask -TaskName "CloudJobScheduler"
Start-ScheduledTask -TaskName "CloudJobScheduler"
```

---

## Adding New Scripts to the VM

To add custom `.ps1`, `.bat`, or `.py` scripts to the running VM:

1. **Via Web Dashboard (Inline Mode)**:
   - Click **"+ New Job"** on the Web UI.
   - Select **Inline Code**.
   - Paste your PowerShell, Batch, or Python code directly into the editor and save!
   - Stored in PostgreSQL and executed on schedule or demand.

2. **Via GCP Cloud Copy (`gcloud compute scp`)**:
   ```powershell
   gcloud compute scp my_new_task.ps1 jobscheduler-win-server:C:/JobScheduler/scripts/ --zone="us-central1-a"
   ```
   Then in the Web UI, specify `my_new_task.ps1` as the Script Path!
