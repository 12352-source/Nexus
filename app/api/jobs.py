from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks
from sqlalchemy.orm import Session
from datetime import datetime, timezone

from app.database import get_db
from app.models import Job, JobRun
from app.schemas import JobCreate, JobUpdate, JobResponse, JobRunResponse
from app.scheduler import scheduler_engine, calculate_next_run

router = APIRouter(prefix="/api/jobs", tags=["Jobs"])


@router.get("", response_model=List[JobResponse])
def list_jobs(
    is_enabled: Optional[bool] = None,
    script_type: Optional[str] = None,
    db: Session = Depends(get_db)
):
    query = db.query(Job)
    if is_enabled is not None:
        query = query.filter(Job.is_enabled == is_enabled)
    if script_type:
        query = query.filter(Job.script_type == script_type.lower())

    jobs = query.order_by(Job.id.asc()).all()
    result = []
    for job in jobs:
        resp = JobResponse.model_validate(job)
        if job.runs:
            resp.latest_run = JobRunResponse.model_validate(job.runs[0])
        result.append(resp)
    return result


@router.post("", response_model=JobResponse, status_code=201)
def create_job(job_in: JobCreate, db: Session = Depends(get_db)):
    # Check for name uniqueness
    existing = db.query(Job).filter(Job.name == job_in.name).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"A job with name '{job_in.name}' already exists.")

    job_data = job_in.model_dump()
    job = Job(**job_data)

    if job.is_enabled and job.schedule_type in ("cron", "interval"):
        job.next_run_at = calculate_next_run(job.schedule_type, job.schedule_value)

    db.add(job)
    db.commit()
    db.refresh(job)
    return JobResponse.model_validate(job)


@router.get("/{job_id}", response_model=JobResponse)
def get_job(job_id: int, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    resp = JobResponse.model_validate(job)
    if job.runs:
        resp.latest_run = JobRunResponse.model_validate(job.runs[0])
    return resp


@router.put("/{job_id}", response_model=JobResponse)
def update_job(job_id: int, job_in: JobUpdate, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    update_data = job_in.model_dump(exclude_unset=True)

    # Check name collision if name changed
    if "name" in update_data and update_data["name"] != job.name:
        existing = db.query(Job).filter(Job.name == update_data["name"]).first()
        if existing:
            raise HTTPException(status_code=400, detail=f"Job name '{update_data['name']}' already exists.")

    for field, value in update_data.items():
        setattr(job, field, value)

    # Recalculate next run if schedule or enabled status changed
    if job.is_enabled and job.schedule_type in ("cron", "interval"):
        job.next_run_at = calculate_next_run(job.schedule_type, job.schedule_value)
    else:
        job.next_run_at = None

    db.commit()
    db.refresh(job)

    resp = JobResponse.model_validate(job)
    if job.runs:
        resp.latest_run = JobRunResponse.model_validate(job.runs[0])
    return resp


@router.delete("/{job_id}", status_code=204)
def delete_job(job_id: int, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    db.delete(job)
    db.commit()
    return None


@router.post("/{job_id}/run")
async def trigger_job(job_id: int, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    # Launch asynchronously via scheduler engine
    import asyncio
    asyncio.create_task(scheduler_engine.execute_job(job.id, trigger_type="manual"))
    return {"message": f"Job '{job.name}' (ID {job.id}) triggered successfully", "job_id": job.id}


@router.post("/{job_id}/toggle", response_model=JobResponse)
def toggle_job(job_id: int, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    job.is_enabled = not job.is_enabled
    if job.is_enabled and job.schedule_type in ("cron", "interval"):
        job.next_run_at = calculate_next_run(job.schedule_type, job.schedule_value)
    else:
        job.next_run_at = None

    db.commit()
    db.refresh(job)

    resp = JobResponse.model_validate(job)
    if job.runs:
        resp.latest_run = JobRunResponse.model_validate(job.runs[0])
    return resp
