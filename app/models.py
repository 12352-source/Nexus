from datetime import datetime, timezone
import json
from sqlalchemy import (
    Column, Integer, String, Text, Boolean, DateTime, Float, ForeignKey
)
from sqlalchemy.orm import relationship
from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class Job(Base):
    __tablename__ = "jobs"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False, index=True)
    description = Column(Text, nullable=True)

    # Script details
    # script_type: "powershell", "batch", "python", "shell"
    script_type = Column(String(20), nullable=False, default="powershell")
    # File path relative to SCRIPTS_DIR or absolute path
    script_path = Column(String(500), nullable=True)
    # Optional inline script content stored directly in DB
    script_content = Column(Text, nullable=True)
    # Arguments string or JSON array
    arguments = Column(Text, nullable=True)
    # Working directory
    working_dir = Column(String(500), nullable=True)
    # Environment variables stored as JSON string
    environment_vars = Column(Text, nullable=True)

    # Schedule configuration
    # schedule_type: "cron", "interval", "file_watch", "manual"
    schedule_type = Column(String(20), nullable=False, default="manual")
    # cron expression (e.g. "*/5 * * * *") or interval like "15m", "2h", "300s"
    schedule_value = Column(String(100), nullable=True)

    # File Watcher Configuration (for schedule_type="file_watch" or hybrid)
    watch_folder = Column(String(500), nullable=True)     # Directory to monitor
    watch_pattern = Column(String(100), nullable=True)    # Glob pattern, e.g. "*.csv", "*.txt", "*.*"
    watch_action = Column(String(50), default="none")     # "none", "archive", "delete"
    archive_folder = Column(String(500), nullable=True)   # Destination for processed files

    # Execution controls
    timeout_seconds = Column(Integer, default=3600, nullable=False)
    is_enabled = Column(Boolean, default=True, nullable=False)
    max_retries = Column(Integer, default=0, nullable=False)
    retry_delay_seconds = Column(Integer, default=10, nullable=False)

    # Runtime tracking
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    next_run_at = Column(DateTime(timezone=True), nullable=True)
    last_status = Column(String(20), nullable=True) # success, failed, running, etc.

    # Relationships
    runs = relationship("JobRun", back_populates="job", cascade="all, delete-orphan", order_by="desc(JobRun.id)")

    def get_environment_dict(self) -> dict:
        if not self.environment_vars:
            return {}
        try:
            return json.loads(self.environment_vars)
        except Exception:
            return {}

    def get_arguments_list(self) -> list:
        if not self.arguments:
            return []
        try:
            parsed = json.loads(self.arguments)
            if isinstance(parsed, list):
                return [str(item) for item in parsed]
        except Exception:
            pass
        # Fall back to splitting by whitespace with quote consideration
        import shlex
        try:
            return shlex.split(self.arguments)
        except Exception:
            return self.arguments.split()


class JobRun(Base):
    __tablename__ = "job_runs"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)

    # trigger_type: "scheduled", "manual", "file_watch", "retry"
    trigger_type = Column(String(20), default="manual", nullable=False)
    # File that triggered this run if file_watch trigger
    triggered_file = Column(String(500), nullable=True)
    # status: "queued", "running", "success", "failed", "timeout", "cancelled"
    status = Column(String(20), default="queued", nullable=False, index=True)

    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    duration_seconds = Column(Float, nullable=True)

    exit_code = Column(Integer, nullable=True)
    stdout = Column(Text, nullable=True)
    stderr = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)

    # Relationship
    job = relationship("Job", back_populates="runs")
