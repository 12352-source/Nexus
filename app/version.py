"""
Single canonical version source of truth for NexusOrchestrator.
Increment APP_VERSION (Semantic Versioning: MAJOR.MINOR.PATCH) and prepend to VERSION_HISTORY on each release.
"""

APP_VERSION = "2.3.2"
RELEASE_DATE = "2026-12-04"

FUTURE_ROADMAP = [
    {
        "id": "roadmap-6-chatops-cards",
        "title": "Microsoft Teams / Slack / PagerDuty Rich Adaptive Cards",
        "status": "Planned Enhancement",
        "summary": "Native webhook Adaptive Cards with color-coded failure/SLA summaries, client short code, stderr preview, and one-click deep-links into the Run Log modal.",
    },
    {
        "id": "roadmap-7-gitops-versioning",
        "title": "GitOps Job Export / Import & Configuration Change Versioning (JSON / YAML)",
        "status": "Planned Enhancement",
        "summary": "Export/promote Client Folders and Job Definitions across DEV -> QA -> PROD with full configuration diff history, audit snapshots, and one-click rollback.",
    },
    {
        "id": "roadmap-8-ha-clustering",
        "title": "Active/Passive High-Availability (HA) PostgreSQL Leader Election",
        "status": "Planned Enhancement",
        "summary": "PostgreSQL advisory-lock leader election enabling dual Windows/Linux scheduler nodes with automatic zero-downtime failover if the primary node goes offline.",
    },
]

VERSION_HISTORY = [
    {
        "version": "2.3.2",
        "date": "2026-12-04",
        "highlights": [
            "Hardened install_windows_server.ps1 native command execution via cmd.exe 2>&1 stream merging so Windows PowerShell ISE never halts on Python stderr migration warnings",
        ],
    },
    {
        "version": "2.3.1",
        "date": "2026-12-04",
        "highlights": [
            "Updated downloadable PDF User Manual, 10-Chapter Interactive Video Walkthrough Simulator, and 1080p HD Voice-Narrated MP4 Video to cover all v2.1–v2.3 enterprise capabilities",
            "Updated Windows Server Installation Guide & README with IIS custom-port HTTPS guidance, AD/OIDC SSO setup, SMS/Email alerting, Log Retention, DAGs, SLAs, Live Tail/Stop, and Blackout Windows",
        ],
    },
    {
        "version": "2.3.0",
        "date": "2026-12-04",
        "highlights": [
            "Added Multi-Step DAG Job Workflows (On-Success & On-Failure downstream job chains with automatic cycle validation and upstream context variables)",
            "Added SLA Watchdog Alerts (Long-Running Duration Warnings without killing the job + Daily HH:MM Completion Deadline Watchdogs via Email & SMS)",
            "Added Active Directory (Windows LogonUserW / LDAP) & OIDC Single Sign-On + AD Group/User Role Mappings + Client Folder-Scoped RBAC permissions",
            "Added Live Streaming Console Output (WebSocket + SSE + IIS-compatible live tail) and 1-click Stop / Cancel Running or Queued Job button",
            "Added Maintenance / Blackout Windows (Weekly & One-Time windows per Client or Server that hold or skip due jobs without false error alerts)",
        ],
    },
    {
        "version": "2.2.0",
        "date": "2026-12-04",
        "highlights": [
            "Added SMS / Text Message Error Notifications with Job-level override -> Client-level fallback across Twilio, REST Webhook, and Carrier Email-to-SMS Gateways (plus SMS_GATEWAY Vault secret support and 1-click Test SMS badge)",
            "Added configurable Execution Log Retention by Max Days and Max Run Iterations (Job Override -> Client Folder Default -> System Default) with automatic post-run & periodic pruning to prevent frequent file-mover log buildup",
            "Pinned right-hand Actions column (sticky right-0) and widened dashboard layout so Run, Pause, Edit, and Delete buttons stay reachable at all times",
        ],
    },
    {
        "version": "2.1.3",
        "date": "2026-12-04",
        "highlights": [
            "Guarded install_windows_server.ps1 against Windows PowerShell 5.1 stderr NativeCommandError when Python logs migration notices",
        ],
    },
    {
        "version": "2.1.2",
        "date": "2026-12-04",
        "highlights": [
            "Hardened startup Vault AES-256-GCM migration to gracefully skip credentials encrypted under a foreign/previous master key instead of blocking server startup",
            "Added prepare_server_copy.ps1 packaging helper to exclude local .venv, .env, .master.key, and scheduler.db when copying updates to servers",
        ],
    },
    {
        "version": "2.1.1",
        "date": "2026-12-04",
        "highlights": [
            "Preserved custom PORT in existing .env when running install_windows_server.ps1 without -Port",
            "Added clean Scheduled Task / Windows Service stop-before-start handling during upgrades",
        ],
    },
    {
        "version": "2.1.0",
        "date": "2026-12-03",
        "highlights": [
            "Upgraded Credential Vault to AES-256-GCM per-secret Envelope Encryption + Windows DPAPI Master Key binding + 600k PBKDF2 / HMAC-SHA512",
            "Added native Bash (.sh / .bash) and Perl (.pl) script execution engines alongside PowerShell, Batch, and Python",
            "Added Job-level override and Client-level fallback Error Alert Email notifications via SMTP / Vault relay",
            "Added dedicated Client Short Code column, single/multi-select Short Code filtering, and clickable sortable column headers",
            "Added searchable categorized Enterprise FAQ and centralized About / Version tracking",
        ],
    },
    {
        "version": "2.0.0",
        "date": "2026-12-02",
        "highlights": [
            "Enterprise Customer Job Folders with inherited server, path, queue, holiday, and domain-permission defaults",
            "Single-Thread FIFO and Multi-Thread Batch Queues, M-F weekday filters, Holiday Calendars, and Downtime Misfire Recovery",
            "Remote Server Execution (WinRM PowerShell, Nexus Remote Agent, OpenSSH), RBAC + Audit Logs, and Multi-Cloud / Windows Server installers",
        ],
    },
]
