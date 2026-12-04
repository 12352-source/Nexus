from datetime import datetime, timezone
import json
import shlex
from sqlalchemy import (
    Column, Integer, String, Text, Boolean, DateTime, Float, ForeignKey
)
from sqlalchemy.orm import relationship
from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class SystemState(Base):
    """Stores persistent engine state such as last heartbeat timestamp (for downtime detection) and runtime flags."""
    __tablename__ = "system_state"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class User(Base):
    """Scheduler user accounts for Role-Based Access Control (RBAC)."""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(80), unique=True, nullable=False, index=True)
    full_name = Column(String(120), nullable=True)
    password_hash = Column(String(255), nullable=False)
    # role: "admin", "operator", "viewer", "credential_rotator"
    role = Column(String(30), nullable=False, default="viewer")
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class ApiKey(Base):
    """API keys for external integrations, CI/CD, and automated domain password rotation."""
    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False)
    key_prefix = Column(String(20), nullable=False)
    key_hash = Column(String(128), unique=True, nullable=False, index=True)
    # role: "admin", "operator", "viewer", "credential_rotator"
    role = Column(String(30), nullable=False, default="credential_rotator")
    is_active = Column(Boolean, default=True, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditLog(Base):
    """Immutable audit log tracking security actions, credential reveals/rotations, and job changes."""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    actor = Column(String(120), nullable=False)
    actor_role = Column(String(40), nullable=False)
    action = Column(String(80), nullable=False, index=True)
    target_type = Column(String(50), nullable=False)
    target_name = Column(String(200), nullable=True)
    details = Column(Text, nullable=True)
    ip_address = Column(String(64), nullable=True)


class Credential(Base):
    """Encrypted Credential Vault for Domain Accounts, FTP/SFTP Sites, File Encryption Keys, and Secrets."""
    __tablename__ = "credentials"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False, index=True)
    # credential_type: "domain_account", "ftp_sftp", "encryption_key", "generic_secret"
    credential_type = Column(String(40), nullable=False, default="domain_account")
    description = Column(Text, nullable=True)

    domain = Column(String(120), nullable=True)      # e.g. "NELNET" or "CORP"
    username = Column(String(200), nullable=True)    # Account username, FTP user, or Key ID
    host = Column(String(255), nullable=True)        # FTP / SFTP hostname or server
    port = Column(Integer, nullable=True)            # e.g. 22 for SFTP, 21 for FTP

    # Encrypted at rest using Fernet (AES-128-CBC + HMAC-SHA256)
    encrypted_secret = Column(Text, nullable=True)   # Encrypted password / passphrase / secret
    encrypted_extra = Column(Text, nullable=True)    # Encrypted JSON (e.g. ssh_host_key_fingerprint, private_key)

    password_updated_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    rotated_by = Column(String(120), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    @property
    def identity_display(self) -> str:
        if self.domain and self.username:
            return f"{self.domain}\\{self.username}"
        return self.username or self.name


class BatchQueue(Base):
    """Named execution queues supporting single-threaded (serial FIFO) and multi-threaded concurrency."""
    __tablename__ = "batch_queues"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False, index=True)
    description = Column(Text, nullable=True)
    # 1 = strict single-threaded FIFO queue; >1 = multi-threaded concurrent limit
    max_concurrency = Column(Integer, nullable=False, default=1)
    is_paused = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class HolidayCalendar(Base):
    """Named holiday calendars (e.g. US Federal & Business Holidays) that jobs can optionally observe."""
    __tablename__ = "holiday_calendars"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False, index=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    dates = relationship("HolidayDate", back_populates="calendar", cascade="all, delete-orphan", order_by="HolidayDate.date_str.asc()")


class HolidayDate(Base):
    """Specific YYYY-MM-DD or recurring *-MM-DD holiday dates within a HolidayCalendar."""
    __tablename__ = "holiday_dates"

    id = Column(Integer, primary_key=True, index=True)
    calendar_id = Column(Integer, ForeignKey("holiday_calendars.id", ondelete="CASCADE"), nullable=False, index=True)
    # Supports exact "2026-12-25" or recurring annual "*-12-25"
    date_str = Column(String(15), nullable=False, index=True)
    name = Column(String(120), nullable=False)

    calendar = relationship("HolidayCalendar", back_populates="dates")


class GlobalVariable(Base):
    """Pre-setup global variables (such as server names, endpoints, environment codes) usable via {{VAR_NAME}}."""
    __tablename__ = "global_variables"

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(100), unique=True, nullable=False, index=True)
    value = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class Customer(Base):
    """Customer Job Folders (plus built-in 'Generic / Internal Support' folder) with inheritable defaults."""
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), unique=True, nullable=False, index=True)
    code = Column(String(50), unique=True, nullable=False, index=True)
    description = Column(Text, nullable=True)
    is_generic = Column(Boolean, default=False, nullable=False)
    is_paused = Column(Boolean, default=False, nullable=False)

    # Customer-level defaults inherited by jobs unless overridden on the job
    default_script_folder = Column(String(500), nullable=True)
    default_working_dir = Column(String(500), nullable=True)
    default_watch_folder = Column(String(500), nullable=True)
    default_archive_folder = Column(String(500), nullable=True)
    default_target_server = Column(String(255), nullable=True)
    default_execution_mode = Column(String(30), default="local", nullable=False)
    default_run_as_credential_id = Column(Integer, ForeignKey("credentials.id", ondelete="SET NULL"), nullable=True)
    default_queue_id = Column(Integer, ForeignKey("batch_queues.id", ondelete="SET NULL"), nullable=True)
    default_holiday_calendar_id = Column(Integer, ForeignKey("holiday_calendars.id", ondelete="SET NULL"), nullable=True)
    default_variables = Column(Text, nullable=True)  # JSON key-value object
    alert_email = Column(String(500), nullable=True)  # Client-level fallback email(s) on job error
    alert_sms = Column(String(500), nullable=True)    # Client-level fallback SMS number(s) on job error
    default_log_retention_days = Column(Integer, nullable=True)      # Client default max log age in days (None = System default, 0 = Unlimited)
    default_log_retention_max_runs = Column(Integer, nullable=True)  # Client default max finished runs kept per job (None = System default, 0 = Unlimited)

    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    jobs = relationship("Job", back_populates="customer")

    def get_variables_dict(self) -> dict:
        if not self.default_variables:
            return {}
        try:
            parsed = json.loads(self.default_variables)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}


class Job(Base):
    __tablename__ = "jobs"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False, index=True)
    description = Column(Text, nullable=True)

    # Customer / Job Folder association
    customer_id = Column(Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True, index=True)

    # Batch Queue association
    queue_id = Column(Integer, ForeignKey("batch_queues.id", ondelete="SET NULL"), nullable=True, index=True)

    # Script details (can live on hard drive via script_path without storing code in DB, or inline)
    # script_type: "powershell", "batch", "python", "shell"
    script_type = Column(String(20), nullable=False, default="powershell")
    script_path = Column(String(500), nullable=True)
    script_content = Column(Text, nullable=True)
    arguments = Column(Text, nullable=True)
    working_dir = Column(String(500), nullable=True)
    environment_vars = Column(Text, nullable=True)

    # Remote / Local Execution & Domain Permissions
    # execution_mode: None (inherit customer) or "local", "remote_winrm", "remote_ssh", "remote_agent"
    execution_mode = Column(String(30), nullable=True)
    target_server = Column(String(255), nullable=True)
    run_as_credential_id = Column(Integer, ForeignKey("credentials.id", ondelete="SET NULL"), nullable=True)
    # JSON list of credential IDs (e.g. FTP credentials, encryption keys) to inject into job environment
    credential_ids = Column(Text, nullable=True)

    # Runtime Prompt Parameters Schema (JSON array of parameter prompts)
    parameters_schema = Column(Text, nullable=True)

    # Schedule configuration
    # schedule_type: "cron", "interval", "daily", "file_watch", "manual"
    schedule_type = Column(String(20), nullable=False, default="manual")
    schedule_value = Column(String(100), nullable=True)
    # Day-of-week filter: comma-separated e.g. "mon,tue,wed,thu,fri" or None/empty for all days
    allowed_days = Column(String(50), nullable=True)

    # Holiday Logic (opt-in per job or inherited from customer; e.g. Software 1 can ignore holidays)
    holiday_calendar_id = Column(Integer, ForeignKey("holiday_calendars.id", ondelete="SET NULL"), nullable=True)
    # holiday_behavior: "ignore", "skip", "next_business_day"
    holiday_behavior = Column(String(30), default="skip", nullable=False)

    # Downtime / Missed Job Recovery Policy
    # misfire_policy: "run_once_immediately", "run_within_grace", "skip_and_log"
    misfire_policy = Column(String(30), default="run_once_immediately", nullable=False)
    misfire_grace_seconds = Column(Integer, default=14400, nullable=False)

    # File Watcher Configuration
    watch_folder = Column(String(500), nullable=True)
    watch_pattern = Column(String(100), nullable=True)
    watch_action = Column(String(50), default="none")
    archive_folder = Column(String(500), nullable=True)

    # Execution controls & Pause support (is_enabled=False pauses the job)
    timeout_seconds = Column(Integer, default=3600, nullable=False)
    is_enabled = Column(Boolean, default=True, nullable=False)
    max_retries = Column(Integer, default=0, nullable=False)
    retry_delay_seconds = Column(Integer, default=10, nullable=False)
    alert_email = Column(String(500), nullable=True)  # Job-level error email(s); falls back to Customer.alert_email if blank
    alert_sms = Column(String(500), nullable=True)    # Job-level error SMS number(s); falls back to Customer.alert_sms if blank
    log_retention_days = Column(Integer, nullable=True)      # Job override max log age in days (None = Inherit Client/System, 0 = Unlimited)
    log_retention_max_runs = Column(Integer, nullable=True)  # Job override max finished runs kept (None = Inherit Client/System, 0 = Unlimited)

    # Runtime tracking
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    next_run_at = Column(DateTime(timezone=True), nullable=True)
    last_status = Column(String(20), nullable=True)

    # Relationships
    customer = relationship("Customer", back_populates="jobs")
    runs = relationship("JobRun", back_populates="job", cascade="all, delete-orphan", order_by="desc(JobRun.id)")

    def get_environment_dict(self) -> dict:
        if not self.environment_vars:
            return {}
        try:
            parsed = json.loads(self.environment_vars)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    def get_credential_ids_list(self) -> list[int]:
        if not self.credential_ids:
            return []
        try:
            parsed = json.loads(self.credential_ids)
            if isinstance(parsed, list):
                return [int(x) for x in parsed if str(x).isdigit()]
        except Exception:
            pass
        return []

    def get_parameters_schema_list(self) -> list[dict]:
        if not self.parameters_schema:
            return []
        try:
            parsed = json.loads(self.parameters_schema)
            if isinstance(parsed, list):
                return [item for item in parsed if isinstance(item, dict) and item.get("name")]
        except Exception:
            pass
        return []

    def get_arguments_list(self, raw_args: str | None = None) -> list[str]:
        arg_source = raw_args if raw_args is not None else self.arguments
        if not arg_source:
            return []
        try:
            parsed = json.loads(arg_source)
            if isinstance(parsed, list):
                return [str(item) for item in parsed]
        except Exception:
            pass
        try:
            return shlex.split(arg_source, posix=False) if "\\" in arg_source else shlex.split(arg_source)
        except Exception:
            return arg_source.split()


class JobRun(Base):
    __tablename__ = "job_runs"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)

    # trigger_type: "scheduled", "manual", "file_watch", "retry", "misfire_recovery", "missed_downtime", "holiday_skipped"
    trigger_type = Column(String(30), default="manual", nullable=False)
    triggered_file = Column(String(500), nullable=True)
    # status: "queued", "running", "success", "failed", "timeout", "cancelled", "missed", "skipped"
    status = Column(String(20), default="queued", nullable=False, index=True)

    queue_name = Column(String(100), nullable=True)
    executed_on_server = Column(String(255), nullable=True)
    executed_as_user = Column(String(200), nullable=True)
    runtime_params = Column(Text, nullable=True)  # JSON object of resolved prompt parameters

    queued_at = Column(DateTime(timezone=True), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    duration_seconds = Column(Float, nullable=True)

    exit_code = Column(Integer, nullable=True)
    stdout = Column(Text, nullable=True)
    stderr = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)

    job = relationship("Job", back_populates="runs")
