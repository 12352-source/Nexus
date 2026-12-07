"""
Offline tests for applying license keys and enforcement (app/api/license.py, app/license_service.py, scheduler gate).
Uses an in-memory DB; no server needed.

Usage:  python test_license_api.py        Exit code: 0 = all passed, 1 = failures.
"""
import asyncio
import sys
from datetime import date, timedelta
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import license as L
from app import license_service as svc
from app.api import license as api
from app.config import settings
from app.database import Base, get_db
from app.models import AuditLog, LicenseKey
from app.security import Principal, get_current_principal, vault_crypto

FAILS = []
ROOT = Path(__file__).resolve().parent


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def main():
    kf = ROOT / "license_private.key"
    if not kf.exists():
        print("SKIP  license_private.key not present (vendor machine only); API tests need it to mint keys")
        return
    priv = serialization.load_pem_private_key(kf.read_bytes(), password=None)

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[get_db] = lambda: db
    who = {"p": Principal(id=1, username="adm", role="admin", auth_method="bearer")}
    app.dependency_overrides[get_current_principal] = lambda: who["p"]
    c = TestClient(app)
    svc.invalidate_cache()

    r = c.get("/api/license")
    check("no key -> state none", r.status_code == 200 and r.json()["state"] == "none", r.text)

    today = date.today()
    good = L.make_key(priv, "ACME", today + timedelta(days=365), "ENT")
    r = c.put("/api/license", json={"key": good})
    check("apply genuine key -> 200 valid", r.status_code == 200 and r.json()["state"] == "valid" and r.json()["licensee"] == "ACME", r.text)
    row = db.query(LicenseKey).first()
    check("stored encrypted (key text not in DB column)", good not in row.encrypted_key and vault_crypto.decrypt_secret(row.encrypted_key).startswith("NXO1-ACME-"))
    check("audit entry written", db.query(AuditLog).filter(AuditLog.action == "LICENSE_APPLIED").count() == 1)

    parts = good.split("-")
    typo = "-".join(parts[:10] + [("A" if parts[10][0] != "A" else "B") + parts[10][1:]] + parts[11:])
    r = c.put("/api/license", json={"key": typo})
    check("mistyped key -> 400 naming the block", r.status_code == 400 and "block 7" in r.json()["detail"].lower(), r.text)
    forged = good.replace(str((today + timedelta(days=365)).year), str(today.year + 20), 1)
    r = c.put("/api/license", json={"key": forged})
    check("edited date -> 400 not genuine", r.status_code == 400 and "not genuine" in r.json()["detail"], r.text)
    check("rejected keys did not replace the active key", c.get("/api/license").json()["licensee"] == "ACME")
    check("rejections are audited", db.query(AuditLog).filter(AuditLog.action == "LICENSE_REJECTED").count() == 2)

    expiring = L.make_key(priv, "ACME", today + timedelta(days=10), "STD")
    r = c.put("/api/license", json={"key": expiring})
    check("renewal replaces old key; state expiring", r.json()["state"] == "expiring" and r.json()["edition"] == "Standard", r.text)
    check("history kept, one active", db.query(LicenseKey).count() == 2 and db.query(LicenseKey).filter(LicenseKey.is_active == True).count() == 1)

    expired = L.make_key(priv, "ACME", today - timedelta(days=L.GRACE_DAYS + 5), "STD")
    c.put("/api/license", json={"key": expired})
    r = c.get("/api/license").json()
    check("long-expired key accepted but state expired", r["state"] == "expired", r)

    who["p"] = Principal(id=2, username="op", role="operator", auth_method="bearer")
    check("operator cannot apply a key", c.put("/api/license", json={"key": good}).status_code == 403)
    check("operator can read status", c.get("/api/license").status_code == 200)
    who["p"] = Principal(id=3, username="rot", role="credential_rotator", auth_method="bearer")
    check("role without 'view' cannot read status", c.get("/api/license").status_code == 403)

    # tampered DB row (someone pastes a fake key straight into the database) is ignored
    db.query(LicenseKey).update({"is_active": False})
    db.add(LicenseKey(encrypted_key=vault_crypto.encrypt_secret(forged), licensee="ACME", edition="ENT", expires_on="2099-01-01", is_active=True))
    db.commit()
    svc.invalidate_cache()
    check("forged key placed in the database is ignored", svc.current_license(db) is None)

    # enforcement gate
    from app.scheduler import scheduler_engine
    old_enf = settings.LICENSE_ENFORCEMENT
    try:
        settings.LICENSE_ENFORCEMENT = False
        svc.invalidate_cache(); svc._cache.update({"at": 1e18, "status": L.evaluate(None)})
        check("enforcement off: never blocks", svc.automatic_runs_blocked() is False)
        settings.LICENSE_ENFORCEMENT = True
        check("enforcement on + no key: blocks", svc.automatic_runs_blocked() is True)
        svc._cache.update({"at": 1e18, "status": L.evaluate(L.License("ACME", "ENT", today + timedelta(days=5)))})
        check("enforcement on + valid key: allows", svc.automatic_runs_blocked() is False)
        svc._cache.update({"at": 1e18, "status": L.evaluate(L.License("ACME", "ENT", today - timedelta(days=3)))})
        check("enforcement on + inside grace period: allows", svc.automatic_runs_blocked() is False)
        svc._cache.update({"at": 1e18, "status": L.evaluate(L.License("ACME", "ENT", today - timedelta(days=60)))})
        check("enforcement on + expired beyond grace: blocks", svc.automatic_runs_blocked() is True)
        for trig in ("scheduled", "file_watch", "retry", "misfire_recovery", "dependency_success"):
            res = asyncio.run(scheduler_engine.enqueue_job(1, trigger_type=trig))
            check(f"blocked license: automatic trigger '{trig}' does not queue", res is None)
    finally:
        settings.LICENSE_ENFORCEMENT = old_enf
        svc.invalidate_cache()

    print(f"\n{len(FAILS)} failure(s)" if FAILS else "\nAll license API tests passed.")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
