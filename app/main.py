from contextlib import asynccontextmanager
import os
import platform
import sys
import logging
from fastapi import FastAPI, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.config import settings
from app.database import init_db, get_db
from app.scheduler import scheduler_engine
from app.executor import find_powershell_executable, find_bash_executable, find_perl_executable
from app.models import Job, JobRun, Customer, BatchQueue, Credential
from app.notifications import is_smtp_ready, is_sms_ready
from app.schemas import SystemStatusResponse
from app.security import is_auth_enforced, vault_crypto
from app.version import APP_VERSION, RELEASE_DATE, VERSION_HISTORY
from app.api.jobs import router as jobs_router
from app.api.runs import router as runs_router
from app.api.customers import router as customers_router
from app.api.queues import router as queues_router
from app.api.holidays import router as holidays_router
from app.api.variables import router as variables_router
from app.api.credentials import router as credentials_router
from app.api.auth import router as auth_router, agent_router

logging.basicConfig(
    level=logging.INFO if not settings.DEBUG else logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("scheduler.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"Starting {settings.APP_NAME} in {settings.APP_ENV} mode...")
    init_db()
    scheduler_engine.start()
    yield
    logger.info("Stopping scheduler engine...")
    await scheduler_engine.stop()
    logger.info("Scheduler shutdown complete.")


app = FastAPI(
    title=settings.APP_NAME,
    description=(
        "Enterprise Multi-Cloud Script Orchestration & Batch Scheduling Platform supporting "
        "Customer Folders, Single/Multi-Thread Queues, Holiday Logic, Encrypted Credential Vault, "
        "Remote Execution, Downtime Misfire Recovery, Runtime Parameters, and RBAC."
    ),
    version=APP_VERSION,
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include Enterprise API Routers
app.include_router(jobs_router)
app.include_router(runs_router)
app.include_router(customers_router)
app.include_router(queues_router)
app.include_router(holidays_router)
app.include_router(variables_router)
app.include_router(credentials_router)
app.include_router(auth_router)
app.include_router(agent_router)

static_dir = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/", include_in_schema=False)
def get_dashboard():
    return FileResponse(os.path.join(static_dir, "index.html"))


@app.get("/health", tags=["System"])
def health_check():
    return {"status": "ok", "app": settings.APP_NAME, "env": settings.APP_ENV, "version": APP_VERSION}


@app.get("/api/docs/pdf", tags=["Documentation"])
def download_pdf_documentation():
    """Serves the complete official NexusOrchestrator User Guide & Operations Manual as a downloadable PDF."""
    pdf_path = os.path.join(static_dir, "Job_Scheduler_User_Guide.pdf")
    if not os.path.exists(pdf_path):
        from app.docs_generator import generate_pdf_manual
        generate_pdf_manual(pdf_path)

    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename="NexusOrchestrator_User_Guide.pdf",
        headers={"Content-Disposition": "attachment; filename=NexusOrchestrator_User_Guide.pdf"}
    )


@app.get("/api/docs/video", tags=["Documentation"])
def download_combined_overview_video():
    """Serves the combined 1080p HD voice-narrated MP4 executive showcase combining all tutorials into one file."""
    mp4_path = os.path.join(static_dir, "NexusOrchestrator_Complete_Overview.mp4")
    if not os.path.exists(mp4_path):
        from app.video_generator import generate_combined_overview_mp4
        generate_combined_overview_mp4(mp4_path)

    return FileResponse(
        mp4_path,
        media_type="video/mp4",
        filename="NexusOrchestrator_Complete_Overview.mp4",
        headers={"Content-Disposition": "attachment; filename=NexusOrchestrator_Complete_Overview.mp4"}
    )


@app.get("/help", include_in_schema=False)
def get_help_page():
    return FileResponse(os.path.join(static_dir, "index.html"))


@app.get("/api/status", response_model=SystemStatusResponse, tags=["System"])
def get_system_status(db: Session = Depends(get_db)):
    total_jobs = db.query(Job).count()
    active_jobs = db.query(Job).filter(Job.is_enabled == True).count()
    paused_jobs = db.query(Job).filter(Job.is_enabled == False).count()
    total_runs = db.query(JobRun).count()
    queued_runs = db.query(JobRun).filter(JobRun.status == "queued").count()
    missed_or_rec = db.query(JobRun).filter(
        JobRun.trigger_type.in_(["misfire_recovery", "missed_downtime"])
    ).count()
    customers_cnt = db.query(Customer).count()
    queues_cnt = db.query(BatchQueue).count()
    creds_cnt = db.query(Credential).count()

    is_windows = platform.system().lower() == "windows"
    ps_detected = find_powershell_executable() is not None

    return SystemStatusResponse(
        app_name=settings.APP_NAME,
        app_version=APP_VERSION,
        release_date=RELEASE_DATE,
        version_history=VERSION_HISTORY,
        app_env=settings.APP_ENV,
        database_type="PostgreSQL" if settings.is_postgres else "SQLite",
        scheduler_running=scheduler_engine.is_running,
        active_jobs_count=active_jobs,
        paused_jobs_count=paused_jobs,
        total_jobs_count=total_jobs,
        total_runs_count=total_runs,
        queued_runs_count=queued_runs,
        missed_or_recovered_count=missed_or_rec,
        customers_count=customers_cnt,
        queues_count=queues_cnt,
        credentials_count=creds_cnt,
        strict_auth_mode=is_auth_enforced(db),
        smtp_configured=is_smtp_ready(db),
        sms_configured=is_sms_ready(db),
        default_log_retention_days=settings.LOG_RETENTION_DAYS,
        default_log_retention_max_runs=settings.LOG_RETENTION_MAX_RUNS_PER_JOB,
        encryption_cipher="AES-256-GCM (Envelope DEK + HKDF-SHA512)",
        key_protection=vault_crypto.key_protection_mode,
        platform=f"{platform.system()} {platform.release()} ({platform.machine()})",
        python_version=sys.version.split()[0],
        powershell_detected=ps_detected,
        batch_supported=is_windows,
        bash_detected=find_bash_executable() is not None,
        perl_detected=find_perl_executable() is not None,
    )
