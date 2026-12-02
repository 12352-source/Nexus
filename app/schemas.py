from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, field_validator


class JobBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, description="Unique job identifier name")
    description: Optional[str] = Field(None, description="Optional description of the job")
    script_type: str = Field("powershell", description="Type of script: 'powershell', 'batch', 'python', 'shell'")
    script_path: Optional[str] = Field(None, description="Path to script file relative to scripts dir or absolute")
    script_content: Optional[str] = Field(None, description="Inline script content to execute directly")
    arguments: Optional[str] = Field(None, description="Command line arguments (space separated or JSON array string)")
    working_dir: Optional[str] = Field(None, description="Working directory for the script execution")
    environment_vars: Optional[str] = Field(None, description="JSON string of key-value environment variables")
    schedule_type: str = Field("manual", description="'cron', 'interval', 'file_watch', or 'manual'")
    schedule_value: Optional[str] = Field(None, description="Cron expression, or interval (e.g. '15m', '2h', '300s')")
    watch_folder: Optional[str] = Field(None, description="Folder path to monitor for file arrival triggers")
    watch_pattern: Optional[str] = Field("*.csv", description="File pattern to match, e.g. '*.csv', '*.txt', '*.*'")
    watch_action: Optional[str] = Field("none", description="Action after processing: 'none', 'archive', 'delete'")
    archive_folder: Optional[str] = Field(None, description="Folder where processed files are moved")
    timeout_seconds: int = Field(3600, ge=1, le=86400, description="Execution timeout limit in seconds")
    is_enabled: bool = Field(True, description="Whether schedule is active")
    max_retries: int = Field(0, ge=0, le=10, description="Number of retries on failure")
    retry_delay_seconds: int = Field(10, ge=1, le=3600, description="Delay before retry in seconds")

    @field_validator("script_type")
    @classmethod
    def validate_script_type(cls, v: str) -> str:
        v = v.lower()
        allowed = {"powershell", "batch", "python", "shell"}
        if v not in allowed:
            raise ValueError(f"script_type must be one of {allowed}")
        return v

    @field_validator("schedule_type")
    @classmethod
    def validate_schedule_type(cls, v: str) -> str:
        v = v.lower()
        allowed = {"cron", "interval", "file_watch", "manual"}
        if v not in allowed:
            raise ValueError(f"schedule_type must be one of {allowed}")
        return v


class JobCreate(JobBase):
    pass


class JobUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    script_type: Optional[str] = None
    script_path: Optional[str] = None
    script_content: Optional[str] = None
    arguments: Optional[str] = None
    working_dir: Optional[str] = None
    environment_vars: Optional[str] = None
    schedule_type: Optional[str] = None
    schedule_value: Optional[str] = None
    watch_folder: Optional[str] = None
    watch_pattern: Optional[str] = None
    watch_action: Optional[str] = None
    archive_folder: Optional[str] = None
    timeout_seconds: Optional[int] = None
    is_enabled: Optional[bool] = None
    max_retries: Optional[int] = None
    retry_delay_seconds: Optional[int] = None


class JobRunResponse(BaseModel):
    id: int
    job_id: int
    trigger_type: str
    triggered_file: Optional[str] = None
    status: str
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    exit_code: Optional[int] = None
    stdout: Optional[str] = None
    stderr: Optional[str] = None
    error_message: Optional[str] = None

    class Config:
        from_attributes = True


class JobResponse(JobBase):
    id: int
    created_at: datetime
    updated_at: datetime
    last_run_at: Optional[datetime] = None
    next_run_at: Optional[datetime] = None
    last_status: Optional[str] = None
    latest_run: Optional[JobRunResponse] = None

    class Config:
        from_attributes = True


class SystemStatusResponse(BaseModel):
    app_name: str
    app_env: str
    database_type: str
    scheduler_running: bool
    active_jobs_count: int
    total_jobs_count: int
    total_runs_count: int
    platform: str
    python_version: str
    powershell_detected: bool
    batch_supported: bool
