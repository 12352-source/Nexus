from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.assistant import RateLimitExceeded, assistant_service
from app.config import settings
from app.database import get_db
from app.security import Principal, log_audit_event, require_permission

router = APIRouter(prefix="/api/assistant", tags=["Help Assistant"])


class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[str] = None


class ChatResponse(BaseModel):
    conversation_id: str
    reply: str
    answered: bool


def _user_key(principal: Principal) -> str:
    return f"{principal.auth_method}:{principal.username}"


@router.get("/status")
def assistant_status(principal: Principal = Depends(require_permission("view"))):
    return {"enabled": settings.assistant_configured}


@router.post("/chat", response_model=ChatResponse)
async def assistant_chat(
    body: ChatRequest,
    principal: Principal = Depends(require_permission("view")),
    db: Session = Depends(get_db),
):
    if not settings.assistant_configured:
        raise HTTPException(status_code=503, detail="The help assistant is not configured on this server.")
    message = (body.message or "").strip()
    if not message:
        raise HTTPException(status_code=422, detail="Message is empty.")
    if len(message) > settings.ASSISTANT_MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=413, detail=f"Message is too long (max {settings.ASSISTANT_MAX_MESSAGE_CHARS} characters).")
    try:
        result = await assistant_service.chat(_user_key(principal), body.conversation_id, message)
    except RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after)})
    # Metadata only: message text is never stored or logged.
    log_audit_event(db, principal, "ASSISTANT_QUERY", "assistant", result["category"], f"chars={len(message)} answered={result['answered']}", None)
    return ChatResponse(conversation_id=result["conversation_id"], reply=result["reply"], answered=result["answered"])


@router.delete("/conversations/{conversation_id}", status_code=204)
def assistant_clear(conversation_id: str, principal: Principal = Depends(require_permission("view"))):
    assistant_service.clear_conversation(_user_key(principal), conversation_id)
    return None
