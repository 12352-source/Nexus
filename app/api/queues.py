from typing import List
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import BatchQueue
from app.schemas import BatchQueueCreate, BatchQueueUpdate, BatchQueueResponse
from app.scheduler import scheduler_engine
from app.security import Principal, require_permission, require_global_permission, log_audit_event

router = APIRouter(prefix="/api/queues", tags=["Batch Queues"])


def _to_queue_resp(q: BatchQueue) -> BatchQueueResponse:
    resp = BatchQueueResponse.model_validate(q)
    running_cnt, waiting_cnt = scheduler_engine.get_queue_stats(q.id)
    resp.active_running_count = running_cnt
    resp.waiting_queued_count = waiting_cnt
    return resp


@router.get("", response_model=List[BatchQueueResponse])
def list_queues(
    principal: Principal = Depends(require_permission("view")),
    db: Session = Depends(get_db),
):
    queues = db.query(BatchQueue).order_by(BatchQueue.id.asc()).all()
    return [_to_queue_resp(q) for q in queues]


@router.post("", response_model=BatchQueueResponse, status_code=201)
def create_queue(
    q_in: BatchQueueCreate,
    request: Request,
    principal: Principal = Depends(require_global_permission("manage_queues")),
    db: Session = Depends(get_db),
):
    if db.query(BatchQueue).filter(BatchQueue.name == q_in.name).first():
        raise HTTPException(status_code=400, detail=f"Batch queue '{q_in.name}' already exists.")

    q = BatchQueue(**q_in.model_dump())
    db.add(q)
    db.commit()
    db.refresh(q)

    log_audit_event(
        db, principal, "QUEUE_CREATED", "queue", q.name,
        f"Created batch queue (max_concurrency={q.max_concurrency})",
        request.client.host if request.client else None
    )
    return _to_queue_resp(q)


@router.put("/{queue_id}", response_model=BatchQueueResponse)
def update_queue(
    queue_id: int,
    q_in: BatchQueueUpdate,
    request: Request,
    principal: Principal = Depends(require_global_permission("manage_queues")),
    db: Session = Depends(get_db),
):
    q = db.query(BatchQueue).filter(BatchQueue.id == queue_id).first()
    if not q:
        raise HTTPException(status_code=404, detail="Batch queue not found.")

    updates = q_in.model_dump(exclude_unset=True)
    for k, v in updates.items():
        setattr(q, k, v)
    db.commit()
    db.refresh(q)

    if scheduler_engine._queue_wakeup:
        scheduler_engine._queue_wakeup.set()

    log_audit_event(
        db, principal, "QUEUE_UPDATED", "queue", q.name,
        f"Updated batch queue ({', '.join(updates.keys())})",
        request.client.host if request.client else None
    )
    return _to_queue_resp(q)


@router.post("/{queue_id}/toggle-pause", response_model=BatchQueueResponse)
def toggle_queue_pause(
    queue_id: int,
    request: Request,
    principal: Principal = Depends(require_global_permission("operate")),
    db: Session = Depends(get_db),
):
    q = db.query(BatchQueue).filter(BatchQueue.id == queue_id).first()
    if not q:
        raise HTTPException(status_code=404, detail="Batch queue not found.")

    q.is_paused = not q.is_paused
    db.commit()
    db.refresh(q)

    if not q.is_paused and scheduler_engine._queue_wakeup:
        scheduler_engine._queue_wakeup.set()

    log_audit_event(
        db, principal, "QUEUE_PAUSED" if q.is_paused else "QUEUE_RESUMED", "queue", q.name,
        f"Queue state set to {'Paused' if q.is_paused else 'Active'}",
        request.client.host if request.client else None
    )
    return _to_queue_resp(q)


@router.delete("/{queue_id}", status_code=204)
def delete_queue(
    queue_id: int,
    request: Request,
    principal: Principal = Depends(require_global_permission("manage_queues")),
    db: Session = Depends(get_db),
):
    q = db.query(BatchQueue).filter(BatchQueue.id == queue_id).first()
    if not q:
        raise HTTPException(status_code=404, detail="Batch queue not found.")
    if q.name in ("Single-Thread-Serial", "Default-MultiThread"):
        raise HTTPException(status_code=400, detail="Built-in system queues cannot be deleted.")

    q_name = q.name
    db.delete(q)
    db.commit()
    log_audit_event(db, principal, "QUEUE_DELETED", "queue", q_name, "Deleted queue", None)
    return None
