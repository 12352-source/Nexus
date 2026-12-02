from contextlib import asynccontextmanager
import os
import platform
import sys
import logging
from fastapi import FastAPI, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.config import settings
from app.database import init_db, get_db
from app.scheduler import scheduler_engine
from app.executor import find_powershell_executable
from app.models import Job, JobRun
from app.schemas import SystemStatusResponse
from app.api.jobs import router as jobs_router
from app.api.runs import router as runs_router

# Setup logging
logging.basicConfig(
    level=logging.INFO if not settings.DEBUG else logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("scheduler.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info(f"Starting {settings.APP_NAME} in {settings.APP_ENV} mode...")
    init_db()
    scheduler_engine.start()
    yield
    # Shutdown
    logger.info("Stopping scheduler engine...")
    await scheduler_engine.stop()
    logger.info("Scheduler shutdown complete.")


app = FastAPI(
    title=settings.APP_NAME,
    description="Cross-platform Cloud Job Scheduler for PowerShell, Batch, and Python scripts with PostgreSQL backend.",
    version="1.0.0",
    lifespan=lifespan
)

# CORS middleware for Cloud Run / browser access
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include API Routers
app.include_router(jobs_router)
app.include_router(runs_router)

# Mount static files
static_dir = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/", include_in_schema=False)
def get_dashboard():
    return FileResponse(os.path.join(static_dir, "index.html"))


@app.get("/health", tags=["System"])
def health_check():
    return {"status": "ok", "app": settings.APP_NAME, "env": settings.APP_ENV}


@app.get("/api/docs/pdf", tags=["Documentation"])
def download_pdf_documentation():
    """Serves the complete official Job Scheduler User Guide & Operations Manual as a downloadable PDF."""
    pdf_path = os.path.join(static_dir, "Job_Scheduler_User_Guide.pdf")
    if not os.path.exists(pdf_path):
        from app.docs_generator import generate_pdf_manual
        generate_pdf_manual(pdf_path)

    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename="Job_Scheduler_User_Guide.pdf",
        headers={"Content-Disposition": "attachment; filename=Job_Scheduler_User_Guide.pdf"}
    )


@app.get("/help", include_in_schema=False)
def get_help_page():
    return FileResponse(os.path.join(static_dir, "index.html"))


@app.get("/api/status", response_model=SystemStatusResponse, tags=["System"])
def get_system_status(db: Session = Depends(get_db)):
    total_jobs = db.query(Job).count()
    active_jobs = db.query(Job).filter(Job.is_enabled == True).count()
    total_runs = db.query(JobRun).count()

    is_windows = platform.system().lower() == "windows"
    ps_detected = find_powershell_executable() is not None

    return SystemStatusResponse(
        app_name=settings.APP_NAME,
        app_env=settings.APP_ENV,
        database_type="PostgreSQL" if settings.is_postgres else "SQLite",
        scheduler_running=scheduler_engine.is_running,
        active_jobs_count=active_jobs,
        total_jobs_count=total_jobs,
        total_runs_count=total_runs,
        platform=f"{platform.system()} {platform.release()} ({platform.machine()})",
        python_version=sys.version.split()[0],
        powershell_detected=ps_detected,
        batch_supported=is_windows
    )
