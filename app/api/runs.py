from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import JobRun
from app.schemas import JobRunResponse
from app.security import Principal, require_permission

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


@router.delete("/clear", status_code=204)
def clear_completed_runs(
    principal: Principal = Depends(require_permission("operate")),
    db: Session = Depends(get_db),
):
    db.query(JobRun).filter(JobRun.status != "running").delete()
    db.commit()
    return None
