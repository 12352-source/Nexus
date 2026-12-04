from typing import List, Optional
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Job, Customer, BatchQueue
from app.notifications import (
    resolve_alert_recipients, resolve_sms_recipients,
    send_test_alert_email_for_job, send_test_alert_sms_for_job
)
from app.schemas import JobCreate, JobUpdate, JobResponse, JobRunResponse, TriggerJobRequest
from app.scheduler import scheduler_engine, calculate_job_next_run, resolve_job_log_retention
from app.security import Principal, require_permission, log_audit_event

router = APIRouter(prefix="/api/jobs", tags=["Jobs"])


def _enrich_job_response(db: Session, job: Job) -> JobResponse:
    resp = JobResponse.model_validate(job)
    if job.runs:
        resp.latest_run = JobRunResponse.model_validate(job.runs[0])

    cust = db.query(Customer).filter(Customer.id == job.customer_id).first() if job.customer_id else None
    if cust:
        resp.customer_name = cust.name
        resp.customer_code = cust.code
        resp.customer_alert_email = cust.alert_email
        resp.customer_alert_sms = cust.alert_sms

    recipients, source = resolve_alert_recipients(job.alert_email, cust.alert_email if cust else None)
    if recipients:
        resp.effective_alert_email = ", ".join(recipients)
        resp.alert_email_source = source

    sms_recipients, sms_source = resolve_sms_recipients(job.alert_sms, cust.alert_sms if cust else None)
    if sms_recipients:
        resp.effective_alert_sms = ", ".join(sms_recipients)
        resp.alert_sms_source = sms_source

    eff_days, eff_max_runs, ret_source = resolve_job_log_retention(job, cust)
    resp.effective_log_retention_days = eff_days
    resp.effective_log_retention_max_runs = eff_max_runs
    resp.log_retention_source = ret_source

    eff_q_id = job.queue_id or (cust.default_queue_id if cust else None)
    if eff_q_id:
        q = db.query(BatchQueue).filter(BatchQueue.id == eff_q_id).first()
        if q:
            resp.effective_queue_name = q.name
    if not resp.effective_queue_name:
        resp.effective_queue_name = "Default-MultiThread"

    resp.effective_server = job.target_server or (cust.default_target_server if cust else None) or "localhost"
    return resp


@router.get("", response_model=List[JobResponse])
def list_jobs(
    is_enabled: Optional[bool] = None,
    script_type: Optional[str] = None,
    customer_id: Optional[int] = None,
    queue_id: Optional[int] = None,
    principal: Principal = Depends(require_permission("view")),
    db: Session = Depends(get_db),
):
    query = db.query(Job)
    if is_enabled is not None:
        query = query.filter(Job.is_enabled == is_enabled)
    if script_type:
        query = query.filter(Job.script_type == script_type.lower())
    if customer_id is not None:
        query = query.filter(Job.customer_id == customer_id)
    if queue_id is not None:
        query = query.filter(Job.queue_id == queue_id)

    jobs = query.order_by(Job.id.asc()).all()
    return [_enrich_job_response(db, job) for job in jobs]


@router.post("", response_model=JobResponse, status_code=201)
def create_job(
    job_in: JobCreate,
    request: Request,
    principal: Principal = Depends(require_permission("manage_jobs")),
    db: Session = Depends(get_db),
):
    existing = db.query(Job).filter(Job.name == job_in.name).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"A job with name '{job_in.name}' already exists.")

    job_data = job_in.model_dump()
    if job_data.get("customer_id") is None:
        generic_cust = db.query(Customer).filter(Customer.code == "GENERIC").first()
        if generic_cust:
            job_data["customer_id"] = generic_cust.id

    job = Job(**job_data)
    db.add(job)
    db.flush()

    if job.is_enabled and job.schedule_type in ("cron", "interval", "daily"):
        job.next_run_at = calculate_job_next_run(db, job)

    db.commit()
    db.refresh(job)

    log_audit_event(
        db, principal, "JOB_CREATED", "job", job.name,
        f"Created {job.script_type} job (schedule={job.schedule_type})",
        request.client.host if request.client else None
    )
    return _enrich_job_response(db, job)


@router.get("/{job_id}", response_model=JobResponse)
def get_job(
    job_id: int,
    principal: Principal = Depends(require_permission("view")),
    db: Session = Depends(get_db),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return _enrich_job_response(db, job)


@router.put("/{job_id}", response_model=JobResponse)
def update_job(
    job_id: int,
    job_in: JobUpdate,
    request: Request,
    principal: Principal = Depends(require_permission("manage_jobs")),
    db: Session = Depends(get_db),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    update_data = job_in.model_dump(exclude_unset=True)

    if "name" in update_data and update_data["name"] != job.name:
        existing = db.query(Job).filter(Job.name == update_data["name"]).first()
        if existing:
            raise HTTPException(status_code=400, detail=f"Job name '{update_data['name']}' already exists.")

    for field, value in update_data.items():
        setattr(job, field, value)

    if job.is_enabled and job.schedule_type in ("cron", "interval", "daily"):
        job.next_run_at = calculate_job_next_run(db, job)
    else:
        job.next_run_at = None

    db.commit()
    db.refresh(job)

    log_audit_event(
        db, principal, "JOB_UPDATED", "job", job.name,
        f"Updated fields: {', '.join(update_data.keys())}",
        request.client.host if request.client else None
    )
    return _enrich_job_response(db, job)


@router.delete("/{job_id}", status_code=204)
def delete_job(
    job_id: int,
    request: Request,
    principal: Principal = Depends(require_permission("manage_jobs")),
    db: Session = Depends(get_db),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    j_name = job.name
    db.delete(job)
    db.commit()

    log_audit_event(
        db, principal, "JOB_DELETED", "job", j_name,
        f"Deleted job ID {job_id}",
        request.client.host if request.client else None
    )
    return None


@router.post("/{job_id}/run")
async def trigger_job(
    job_id: int,
    request: Request,
    trigger_req: Optional[TriggerJobRequest] = Body(default=None),
    principal: Principal = Depends(require_permission("operate")),
    db: Session = Depends(get_db),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    runtime_params = trigger_req.runtime_params if trigger_req else None

    # Validate any required runtime prompt parameters if none provided and no default exists
    for p_def in job.get_parameters_schema_list():
        if p_def.get("required") and p_def.get("default") in (None, ""):
            p_name = p_def["name"]
            if not runtime_params or p_name not in runtime_params or str(runtime_params[p_name]).strip() == "":
                raise HTTPException(
                    status_code=400,
                    detail=f"Missing required runtime parameter '{p_name}' ({p_def.get('label', p_name)})."
                )

    run_id = await scheduler_engine.enqueue_job(
        job.id,
        trigger_type="manual",
        runtime_params=runtime_params,
    )
    log_audit_event(
        db, principal, "JOB_TRIGGERED", "job", job.name,
        f"Triggered manual run #{run_id}" + (f" with params {list(runtime_params.keys())}" if runtime_params else ""),
        request.client.host if request.client else None
    )
    return {
        "message": f"Job '{job.name}' (ID {job.id}) queued for execution",
        "job_id": job.id,
        "run_id": run_id,
    }


@router.post("/{job_id}/toggle", response_model=JobResponse)
def toggle_job(
    job_id: int,
    request: Request,
    principal: Principal = Depends(require_permission("operate")),
    db: Session = Depends(get_db),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    job.is_enabled = not job.is_enabled
    if job.is_enabled and job.schedule_type in ("cron", "interval", "daily"):
        job.next_run_at = calculate_job_next_run(db, job)
    else:
        job.next_run_at = None

    db.commit()
    db.refresh(job)

    action_label = "JOB_RESUMED" if job.is_enabled else "JOB_PAUSED"
    log_audit_event(
        db, principal, action_label, "job", job.name,
        f"Job state set to {'Active' if job.is_enabled else 'Paused'}",
        request.client.host if request.client else None
    )
    return _enrich_job_response(db, job)


@router.post("/check-misfires")
async def trigger_misfire_recovery_scan(
    principal: Principal = Depends(require_permission("operate")),
):
    """Triggers an immediate scan for missed/overdue jobs caused by server downtime."""
    summary = await scheduler_engine.check_and_recover_missed_jobs()
    return {"status": "ok", **summary}


@router.post("/{job_id}/test-alert-email")
async def trigger_test_alert_email(
    job_id: int,
    principal: Principal = Depends(require_permission("operate")),
):
    """Verifies Job -> Client fallback email resolution and sends a test alert email if SMTP is configured."""
    outcome = await send_test_alert_email_for_job(job_id)
    if outcome.get("error") == "Job not found":
        raise HTTPException(status_code=404, detail="Job not found")
    return outcome


@router.post("/{job_id}/test-alert-sms")
async def trigger_test_alert_sms(
    job_id: int,
    principal: Principal = Depends(require_permission("operate")),
):
    """Verifies Job -> Client fallback SMS resolution and sends a test text message if SMS gateway is configured."""
    outcome = await send_test_alert_sms_for_job(job_id)
    if outcome.get("error") == "Job not found":
        raise HTTPException(status_code=404, detail="Job not found")
    return outcome
