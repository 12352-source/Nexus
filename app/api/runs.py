from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import JobRun
from app.scheduler import prune_job_runs
from app.schemas import JobRunResponse
from app.security import Principal, require_permission, log_audit_event

router = APIRouter(prefix="/api/runs", tags=["Execution Runs"])


@router.get("", response_model=List[JobRunResponse])
def list_runs(
    job_id: Optional[int] = None,
    status: Optional[str] = None,
    limit: int = Query(50, ge=1, le=500),
    principal: Principal = Depends(require_permission("view")),
    db: Session = Depends(get_db),
):
    query = db.query(JobRun)
    if job_id is not None:
        query = query.filter(JobRun.job_id == job_id)
    if status:
        query = query.filter(JobRun.status == status.lower())

    runs = query.order_by(JobRun.id.desc()).limit(limit).all()
    return [JobRunResponse.model_validate(r) for r in runs]


@router.post("/prune")
def prune_runs_by_retention(
    request: Request,
    job_id: Optional[int] = Query(None, description="Optional job_id to prune; omit to enforce retention across all jobs"),
    principal: Principal = Depends(require_permission("operate")),
    db: Session = Depends(get_db),
):
    """Enforces Job -> Client -> System log retention policies (max days & max iterations) immediately."""
    summary = prune_job_runs(db, job_id=job_id)
    db.commit()
    log_audit_event(
        db,
        principal,
        "LOGS_PRUNED_RETENTION",
        "job_runs",
        f"job:{job_id}" if job_id else "all_jobs",
        f"Pruned {summary['deleted_total']} finished log(s) ({summary['deleted_by_count']} excess iterations, {summary['deleted_by_age']} expired age)",
        request.client.host if request.client else None,
    )
    return {"status": "ok", **summary}


@router.delete("/clear", status_code=204)
def clear_completed_runs(
    principal: Principal = Depends(require_permission("operate")),
    db: Session = Depends(get_db),
):
    db.query(JobRun).filter(JobRun.status.notin_(["running", "queued"])).delete(synchronize_session=False)
    db.commit()
    return None


@router.get("/{run_id}", response_model=JobRunResponse)
def get_run(
    run_id: int,
    principal: Principal = Depends(require_permission("view")),
    db: Session = Depends(get_db),
):
    run = db.query(JobRun).filter(JobRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Execution run record not found")
    return JobRunResponse.model_validate(run)
