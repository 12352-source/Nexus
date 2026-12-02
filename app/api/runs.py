from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import JobRun
from app.schemas import JobRunResponse

router = APIRouter(prefix="/api/runs", tags=["Runs"])


@router.get("", response_model=List[JobRunResponse])
def list_runs(
    job_id: Optional[int] = None,
    status: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db)
):
    query = db.query(JobRun)
    if job_id is not None:
        query = query.filter(JobRun.job_id == job_id)
    if status is not None:
        query = query.filter(JobRun.status == status.lower())

    runs = query.order_by(JobRun.id.desc()).offset(offset).limit(limit).all()
    return [JobRunResponse.model_validate(r) for r in runs]


@router.get("/{run_id}", response_model=JobRunResponse)
def get_run(run_id: int, db: Session = Depends(get_db)):
    run = db.query(JobRun).filter(JobRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run record not found")
    return JobRunResponse.model_validate(run)


@router.delete("/clear")
def clear_runs(job_id: Optional[int] = None, db: Session = Depends(get_db)):
    query = db.query(JobRun)
    if job_id is not None:
        query = query.filter(JobRun.job_id == job_id)
    count = query.delete(synchronize_session=False)
    db.commit()
    return {"message": f"Deleted {count} execution records"}
