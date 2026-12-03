"""
Single canonical version source of truth for NexusOrchestrator.
Increment APP_VERSION (Semantic Versioning: MAJOR.MINOR.PATCH) and prepend to VERSION_HISTORY on each release.
"""

APP_VERSION = "2.1.0"
RELEASE_DATE = "2026-12-03"

VERSION_HISTORY = [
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
