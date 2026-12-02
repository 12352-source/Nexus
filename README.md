# NexusOrchestrator

**Enterprise Multi-Cloud Script Orchestration & Batch Job Scheduling Platform**

NexusOrchestrator is a zero-lock-in enterprise automation engine built to orchestrate **PowerShell (`.ps1`)**, **Windows Batch (`.bat` / `.cmd`)**, **Python (`.py`)**, and **Shell (`.sh`)** workloads across **On-Premises Windows/Linux**, **AWS (ECS Fargate, EC2, RDS)**, **Google Cloud Platform (Cloud Run, GCE, Cloud SQL)**, and **Docker**.

---

## Enterprise Capabilities

### 1. Flexible Scheduling, M–F Weekdays & Holiday Calendars
- **Repeat Every X Minutes / Hours**: Native human-friendly intervals (`15m`, `2h`) without writing raw cron math.
- **Monday–Friday & Specific Days of the Week**: Restrict any interval, daily schedule, cron job, or file trigger to `Mon–Fri` or specific weekdays (e.g. `Tue, Thu`).
- **Daily Wall-Clock Schedules & Full 5-Part Cron**: Schedule exact local times (`08:30`) or complex cron expressions (`0 8 * * 1-5`).
- **Opt-In Holiday Logic (e.g., Software 1 vs. Software 2)**: Named Holiday Calendars (`US Federal & Business Holidays` seeded out-of-the-box) with per-job/per-customer behavior (`Skip`, `Defer to Next Business Day`, or `Ignore` for systems like Software 1).

### 2. Internal FTP / SFTP Polling (PowerShell + WinSCP) & File Arrival Triggers
- **Self-Service FTP/FTPS/SFTP Polling**: Includes [`scripts/sample_winscp_ftp_poll.ps1`](scripts/sample_winscp_ftp_poll.ps1) supporting both **WinSCP** (`.NET Assembly` & `WinSCP.com` CLI — free) and PowerShell, automatically pulling encrypted credentials from the Vault without needing external MFT team intervention.
- **File Arrival Directory Watcher**: Monitors local or UNC network drop folders (`\\fileserver\incoming\*.csv`) with safe write-lock stability verification and post-processing **Auto-Archive** or **Delete**.

### 3. Batch Queues (Single-Thread Serial & Multi-Thread Parallel)
- **Single-Threaded Queues (`max_concurrency = 1`)**: Strict FIFO serial execution to prevent system overload and stop dependent jobs from colliding.
- **Multi-Threaded Queues (`max_concurrency = N`)**: Concurrent parallel execution for jobs that must not wait behind single-thread bottlenecks.
- **Granular Pause / Resume**: Pause individual jobs, entire Batch Queues, or entire Customer Job Folders with one click.

### 4. Customer Job Folders & Inherited Customer-Level Defaults
- Dedicated **Customer Job Folders** plus a built-in **`Generic / Internal Support`** (`GENERIC`) folder for non-customer operational tasks.
- Define defaults once per Customer — **Default Paths** (Script, Working, Watch, Archive), **Default Domain Account Permissions**, **Default Server Names**, **Default Queue**, **Default Holiday Calendar**, and **Pre-Setup Customer Variables** — inherited automatically by jobs in that folder.

### 5. Local & Remote Server Execution + Disk-Based Scripts
- **Store Scripts on Hard Drive**: Execute scripts directly from disk or UNC shares (`script_path`) with zero script code stored inside the database (or optionally use inline DB scripts).
- **Local or Remote Target Servers**: Run locally or dispatch remotely via **Windows PowerShell Remoting (`WinRM / Invoke-Command`)**, **OpenSSH**, or **Nexus Worker Agent HTTP**.

### 6. Server Downtime & Missed Job Recovery
- Continuous persistent `SystemState` heartbeats detect missed job windows (especially critical once-per-day jobs) if the server was offline or rebooting.
- Configurable per-job misfire policies: **Catch Up Immediately (Run Once)**, **Catch Up Within Grace Window**, or **Skip & Log as Missed**.

### 7. Encrypted Credential Vault, External Password Rotation & RBAC
- **AES / Fernet Database Encryption**: Domain accounts, FTP/SFTP logins, file encryption keys, and generic secrets are encrypted at rest inside PostgreSQL/SQLite.
- **External Domain Password Rotation API**: External password rotators (Active Directory scripts, CyberArk, BeyondTrust) can update stored domain passwords automatically via `PUT /api/credentials/by-name/{name}/rotate-password` or [`scripts/rotate_domain_password.ps1`](scripts/rotate_domain_password.ps1).
- **Controlled Retrieval & Log Redaction**: Secrets inject into job memory at runtime (automatically redacted from `stdout`/`stderr` console logs) and can be retrieved via audited Admin-only endpoints.
- **Role-Based Access Control (RBAC) & Audit Trail**: Built-in `admin`, `operator`, `credential_rotator`, and `viewer` roles, API Keys (`nxk_...`), and an immutable Security Audit Log.

### 8. Pre-Setup Variables & Interactive Runtime Prompt Parameters
- **Pre-Setup Variables**: Global and Customer variables (`{{PRIMARY_FTP_HOST}}`, `{{CUSTOMER_SERVER}}`) substituted automatically into arguments, paths, and scripts.
- **Interactive Runtime Prompts**: Jobs can define prompt questions that pop up in the Web UI when an operator clicks **Run**, injecting the operator's answers directly into the job execution.

---

## Quick Start

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

- **Web Dashboard:** `http://localhost:8080`
- **In-App Help & Voice-Narrated Videos:** `http://localhost:8080/help`
- **Downloadable PDF Manual:** `http://localhost:8080/api/docs/pdf`
- **Interactive OpenAPI / Swagger Docs:** `http://localhost:8080/docs`
- **Multi-Cloud GCP & AWS Deployment Guide:** [`CLOUD_DEPLOYMENT_GUIDE_GCP_AWS.md`](CLOUD_DEPLOYMENT_GUIDE_GCP_AWS.md)
- **Windows Server Installation Guide (2019/2022/2025):** [`WINDOWS_SERVER_INSTALLATION_GUIDE.md`](WINDOWS_SERVER_INSTALLATION_GUIDE.md)
