from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import license as L
from app import license_service as svc
from app.config import settings
from app.database import get_db
from app.models import LicenseKey
from app.security import Principal, log_audit_event, require_permission, vault_crypto

router = APIRouter(prefix="/api/license", tags=["License"])


class LicenseApply(BaseModel):
    key: str


def _status_payload(db: Session) -> dict:
    st = svc.get_status(db, use_cache=False)
    lic = st.license
    return {
        "state": st.state,
        "message": st.message,
        "licensee": lic.licensee if lic else None,
        "edition": lic.edition_name if lic else None,
        "expires_on": lic.expires_on.isoformat() if lic else None,
        "perpetual": bool(lic and lic.perpetual),
        "days_left": st.days_left,
        "grace_ends_on": st.grace_ends_on.isoformat() if st.grace_ends_on else None,
        "enforced": settings.LICENSE_ENFORCEMENT,
        "automatic_runs_stopped": bool(settings.LICENSE_ENFORCEMENT and st.blocks_automatic_runs),
    }


@router.get("")
def get_license(principal: Principal = Depends(require_permission("view")), db: Session = Depends(get_db)):
    return _status_payload(db)


@router.put("")
def apply_license(
    body: LicenseApply,
    request: Request,
    principal: Principal = Depends(require_permission("manage_credentials")),
    db: Session = Depends(get_db),
):
    """Verifies the key (signature, date, typos) and, only if genuine, stores it encrypted and makes it the active key."""
    try:
        lic = L.parse_key(body.key)
    except L.LicenseError as exc:
        log_audit_event(db, principal, "LICENSE_REJECTED", "license", None, str(exc)[:200], request.client.host if request.client else None)
        raise HTTPException(status_code=400, detail=str(exc))
    canonical = body.key
    db.query(LicenseKey).filter(LicenseKey.is_active == True).update({"is_active": False})  # noqa: E712
    db.add(LicenseKey(
        encrypted_key=vault_crypto.encrypt_secret("".join(canonical.split()).upper()),
        licensee=lic.licensee, edition=lic.edition, expires_on=lic.expires_on.isoformat(),
        applied_by=principal.username, is_active=True,
    ))
    db.commit()
    svc.invalidate_cache()
    log_audit_event(db, principal, "LICENSE_APPLIED", "license", lic.licensee,
                    f"edition={lic.edition} expires={lic.expires_on.isoformat()}", request.client.host if request.client else None)
    return _status_payload(db)
