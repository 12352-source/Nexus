import secrets
from typing import List
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.executor import run_script
from app.models import User, ApiKey, AuditLog, SystemState
from app.schemas import (
    LoginRequest, LoginResponse, UserCreate, UserUpdate, UserResponse,
    ApiKeyCreate, ApiKeyCreatedResponse, ApiKeyResponse, AuditLogResponse,
    RemoteAgentExecuteRequest
)
from app.security import (
    Principal, ROLE_PERMISSIONS, get_current_principal, require_permission,
    hash_password, password_needs_rehash, verify_password, create_access_token, generate_api_key,
    is_auth_enforced, log_audit_event, vault_crypto, wrap_env_master_key_with_dpapi, IS_WINDOWS
)

router = APIRouter(prefix="/api/auth", tags=["RBAC & Access Control"])
agent_router = APIRouter(prefix="/api/agent", tags=["Remote Execution Worker Agent"])


@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == req.username.strip()).first()
    if not user or not user.is_active or not verify_password(req.password, user.password_hash):
        log_audit_event(
            db, None, "LOGIN_FAILED", "user", req.username,
            "Invalid credentials or inactive user",
            request.client.host if request.client else None
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password.")

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(req.password)
        db.commit()

    token = create_access_token(user.id, user.username, user.role)
    perms = sorted(list(ROLE_PERMISSIONS.get(user.role, set())))

    log_audit_event(
        db, Principal(user.id, user.username, user.role, "bearer"),
        "LOGIN_SUCCESS", "user", user.username, f"Signed in with role '{user.role}'",
        request.client.host if request.client else None
    )
    return LoginResponse(
        access_token=token,
        username=user.username,
        full_name=user.full_name,
        role=user.role,
        permissions=perms,
    )


@router.get("/me")
def get_me(
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    perms = sorted(list(ROLE_PERMISSIONS.get(principal.role, set())))
    return {
        "username": principal.username,
        "role": principal.role,
        "auth_method": principal.auth_method,
        "permissions": perms,
        "strict_auth_mode": is_auth_enforced(db),
        "encryption_cipher": "AES-256-GCM (Envelope DEK + HKDF-SHA512)",
        "key_protection": vault_crypto.key_protection_mode,
        "is_windows": IS_WINDOWS,
    }


@router.post("/dpapi-wrap-key")
def protect_env_key_with_dpapi(
    request: Request,
    principal: Principal = Depends(require_permission("manage_users")),
    db: Session = Depends(get_db),
):
    """Wraps a plaintext ENCRYPTION_MASTER_KEY in .env on Windows Server using Machine-Bound Windows DPAPI."""
    try:
        message = wrap_env_master_key_with_dpapi()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    log_audit_event(
        db, principal, "MASTER_KEY_DPAPI_WRAPPED", "system", "encryption_master_key",
        message,
        request.client.host if request.client else None,
    )
    return {"status": "ok", "message": message, "key_protection": vault_crypto.key_protection_mode}


@router.post("/strict-mode")
def set_strict_auth_mode(
    enabled: bool = Body(..., embed=True),
    request: Request = None,
    principal: Principal = Depends(require_permission("manage_users")),
    db: Session = Depends(get_db),
):
    row = db.query(SystemState).filter(SystemState.key == "strict_auth_mode").first()
    if not row:
        row = SystemState(key="strict_auth_mode", value="true" if enabled else "false")
        db.add(row)
    else:
        row.value = "true" if enabled else "false"
    db.commit()

    log_audit_event(
        db, principal, "STRICT_AUTH_CHANGED", "system", "strict_auth_mode",
        f"Strict authentication requirement set to {enabled}",
        request.client.host if (request and request.client) else None
    )
    return {"strict_auth_mode": is_auth_enforced(db)}


@router.get("/users", response_model=List[UserResponse])
def list_users(
    principal: Principal = Depends(require_permission("manage_users")),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.id.asc()).all()
    return [UserResponse.model_validate(u) for u in users]


@router.post("/users", response_model=UserResponse, status_code=201)
def create_user(
    u_in: UserCreate,
    request: Request,
    principal: Principal = Depends(require_permission("manage_users")),
    db: Session = Depends(get_db),
):
    uname = u_in.username.strip()
    if db.query(User).filter(User.username == uname).first():
        raise HTTPException(status_code=400, detail=f"Username '{uname}' already exists.")

    u = User(
        username=uname,
        full_name=u_in.full_name,
        password_hash=hash_password(u_in.password),
        role=u_in.role,
        is_active=u_in.is_active,
    )
    db.add(u)
    db.commit()
    db.refresh(u)

    log_audit_event(
        db, principal, "USER_CREATED", "user", u.username,
        f"Created user with role '{u.role}'",
        request.client.host if request.client else None
    )
    return UserResponse.model_validate(u)


@router.put("/users/{user_id}", response_model=UserResponse)
def update_user(
    user_id: int,
    u_in: UserUpdate,
    principal: Principal = Depends(require_permission("manage_users")),
    db: Session = Depends(get_db),
):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User not found.")

    updates = u_in.model_dump(exclude_unset=True)
    if "password" in updates:
        pw = updates.pop("password")
        if pw:
            u.password_hash = hash_password(pw)
    if "role" in updates and updates["role"]:
        updates["role"] = updates["role"].lower().strip()

    for k, v in updates.items():
        setattr(u, k, v)
    db.commit()
    db.refresh(u)

    log_audit_event(db, principal, "USER_UPDATED", "user", u.username, f"Role={u.role}, Active={u.is_active}", None)
    return UserResponse.model_validate(u)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(
    user_id: int,
    principal: Principal = Depends(require_permission("manage_users")),
    db: Session = Depends(get_db),
):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User not found.")
    if u.username == "admin":
        raise HTTPException(status_code=400, detail="Primary admin account cannot be deleted.")
    uname = u.username
    db.delete(u)
    db.commit()
    log_audit_event(db, principal, "USER_DELETED", "user", uname, None, None)
    return None


@router.get("/api-keys", response_model=List[ApiKeyResponse])
def list_api_keys(
    principal: Principal = Depends(require_permission("manage_users")),
    db: Session = Depends(get_db),
):
    keys = db.query(ApiKey).order_by(ApiKey.id.desc()).all()
    return [ApiKeyResponse.model_validate(k) for k in keys]


@router.post("/api-keys", response_model=ApiKeyCreatedResponse, status_code=201)
def create_api_key_endpoint(
    k_in: ApiKeyCreate,
    principal: Principal = Depends(require_permission("manage_users")),
    db: Session = Depends(get_db),
):
    if db.query(ApiKey).filter(ApiKey.name == k_in.name.strip()).first():
        raise HTTPException(status_code=400, detail=f"API Key name '{k_in.name}' already exists.")

    raw_key, prefix, k_hash = generate_api_key()
    rec = ApiKey(
        name=k_in.name.strip(),
        key_prefix=prefix,
        key_hash=k_hash,
        role=k_in.role.lower().strip(),
        is_active=True,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)

    log_audit_event(db, principal, "API_KEY_CREATED", "api_key", rec.name, f"Role='{rec.role}'", None)
    return ApiKeyCreatedResponse(
        id=rec.id,
        name=rec.name,
        key_prefix=rec.key_prefix,
        raw_api_key=raw_key,
        role=rec.role,
        created_at=rec.created_at,
    )


@router.delete("/api-keys/{key_id}", status_code=204)
def revoke_api_key(
    key_id: int,
    principal: Principal = Depends(require_permission("manage_users")),
    db: Session = Depends(get_db),
):
    rec = db.query(ApiKey).filter(ApiKey.id == key_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="API Key not found.")
    k_name = rec.name
    db.delete(rec)
    db.commit()
    log_audit_event(db, principal, "API_KEY_REVOKED", "api_key", k_name, None, None)
    return None


@router.get("/audit-logs", response_model=List[AuditLogResponse])
def list_audit_logs(
    limit: int = Query(100, ge=1, le=500),
    principal: Principal = Depends(require_permission("view")),
    db: Session = Depends(get_db),
):
    logs = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()
    return [AuditLogResponse.model_validate(item) for item in logs]


@agent_router.post("/execute")
async def execute_remote_agent_task(
    req: RemoteAgentExecuteRequest,
    request: Request,
):
    """
    Worker Agent endpoint enabling a primary NexusOrchestrator server to execute jobs on
    remote Windows or Linux servers running NexusOrchestrator in agent mode.
    """
    supplied_secret = request.headers.get("X-Agent-Secret", "")
    if not supplied_secret or not secrets.compare_digest(supplied_secret, settings.AGENT_SHARED_SECRET):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid X-Agent-Secret.")

    res = await run_script(
        script_type=req.script_type,
        script_path=req.script_path,
        script_content=req.script_content,
        arguments=req.arguments,
        working_dir=req.working_dir,
        env_vars=req.env_vars,
        timeout_seconds=req.timeout_seconds,
        execution_mode="local",
    )
    return {
        "exit_code": res.exit_code,
        "stdout": res.stdout,
        "stderr": res.stderr,
        "status": res.status,
        "error_message": res.error_message,
        "duration_seconds": res.duration_seconds,
        "executed_as_user": res.executed_as_user,
    }
