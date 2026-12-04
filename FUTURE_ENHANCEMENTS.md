# NexusOrchestrator — Future Enhancement Ideas (Internal Notes)

**Status: ideas only — not a roadmap and not a commitment.** These are not shown anywhere in the application, its API, or the PDF manual, and nothing here is promised to anyone. Revisit and prioritize once there are real users and real feedback.

Context: these ideas follow the **v2.3.0** release (Multi-Step DAG Workflows, SLA Watchdog Alerts, Active Directory / OIDC SSO + Client Folder-Scoped RBAC, Live Streaming Console + 1-Click Stop/Cancel, and Maintenance / Blackout Windows).

---

## 1. Microsoft Teams / Slack / PagerDuty Rich Adaptive Cards
* **Goal:** Complement SMTP Email and SMS/Text alerting with rich chat and incident-management integrations.
* **Possible capabilities:**
  * Native **Microsoft Teams Workflow / Adaptive Card** webhooks, **Slack Block Kit** webhooks, and **PagerDuty Events API v2** triggers (inheritable via `Job Override -> Client Folder Fallback`, matching Email & SMS).
  * Color-coded status banners (`FAILED`, `TIMEOUT`, `SLA LONG-RUNNING`, `SLA MISSED DEADLINE`) displaying Client Short Code, Target Server, Exit Code, `stderr` tail, and a direct button opening the NexusOrchestrator Run Console.
  * PagerDuty auto-deduplication (`dedup_key` per job) and automatic incident resolution (`resolve` event) when the subsequent retry or next run succeeds.

---

## 2. GitOps Job Export / Import & Change Versioning (`JSON` / `YAML`)
* **Goal:** Streamline promotion of Client Folders and Job Definitions across `DEV -> QA -> PROD` environments with full change history and rollback.
* **Possible capabilities:**
  * One-click & CLI export/import of individual jobs or entire Client Folders (with environment-specific server/path variable mapping and Vault credential name references—never exporting raw secrets).
  * Immutable `job_revisions` snapshots captured automatically on every `CREATE` / `UPDATE` showing who changed which schedule, argument, or script path, with side-by-side diff view and 1-click **Restore Previous Version**.
  * Optional two-person change approval workflow (`operator` proposes -> `admin` approves) for production schedules.

---

## 3. Active/Passive High-Availability (HA) Cluster Locking
* **Goal:** Eliminate single-host scheduler SPOF for mission-critical enterprise deployments backed by PostgreSQL.
* **Possible capabilities:**
  * PostgreSQL session/transaction advisory lock (`pg_try_advisory_lock`) + heartbeat lease table for deterministic Active/Standby leader election across two or more Windows Server / Linux / Cloud Run nodes.
  * Standby node serves read/UI traffic and promotes itself to Active Scheduler Engine automatically within seconds if the primary node stops renewing its lease (during OS patching, reboot, or hardware failure), seamlessly picking up queued jobs without duplicate dispatches.
