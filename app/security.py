import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass
from typing import Optional, Set
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db

logger = logging.getLogger("scheduler.security")


# ==============================================================================
# 1. CREDENTIAL VAULT ENCRYPTION (AES-128-CBC + HMAC-SHA256 via Fernet)
# ==============================================================================
class CredentialVaultCrypto:
    """Provides authenticated symmetric encryption for secrets stored at rest in the database."""

    def __init__(self):
        self._fernet: Optional[Fernet] = None

    def _get_fernet(self) -> Fernet:
        if self._fernet is not None:
            return self._fernet

        raw_key = (settings.ENCRYPTION_MASTER_KEY or "").strip()
        if raw_key:
            try:
                # Try direct Fernet base64 key first
                self._fernet = Fernet(raw_key.encode("utf-8"))
                return self._fernet
            except Exception:
                # Derive valid 32-byte Fernet key from arbitrary passphrase
                kdf = PBKDF2HMAC(
                    algorithm=hashes.SHA256(),
                    length=32,
                    salt=b"nexus-orchestrator-vault-kdf-salt",
                    iterations=200_000,
                )
                derived = base64.urlsafe_b64encode(kdf.derive(raw_key.encode("utf-8")))
                self._fernet = Fernet(derived)
                return self._fernet

        # Otherwise load or generate persistent local .master.key
        key_file = settings.MASTER_KEY_FILE
        if key_file.exists():
            key_bytes = key_file.read_text(encoding="utf-8").strip().encode("utf-8")
            self._fernet = Fernet(key_bytes)
            return self._fernet

        generated = Fernet.generate_key()
        key_file.write_bytes(generated)
        try:
            os.chmod(key_file, 0o600)
        except Exception:
            pass
        logger.info(f"Generated new Credential Vault encryption master key at {key_file}")
        self._fernet = Fernet(generated)
        return self._fernet

    def encrypt_secret(self, plaintext: Optional[str]) -> Optional[str]:
        if plaintext is None or plaintext == "":
            return None
        token = self._get_fernet().encrypt(plaintext.encode("utf-8"))
        return token.decode("utf-8")

    def decrypt_secret(self, ciphertext: Optional[str]) -> Optional[str]:
        if not ciphertext:
            return None
        try:
            plain = self._get_fernet().decrypt(ciphertext.encode("utf-8"))
            return plain.decode("utf-8")
        except InvalidToken:
            logger.error("Failed to decrypt credential secret: Invalid encryption master key or corrupted token.")
            raise ValueError("Unable to decrypt secret with current encryption master key.")

    def encrypt_json(self, data: Optional[dict]) -> Optional[str]:
        if not data:
            return None
        return self.encrypt_secret(json.dumps(data))

    def decrypt_json(self, ciphertext: Optional[str]) -> dict:
        if not ciphertext:
            return {}
        raw = self.decrypt_secret(ciphertext)
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}


vault_crypto = CredentialVaultCrypto()


# ==============================================================================
# 2. PASSWORD HASHING, API KEYS & SIGNED SESSION TOKENS
# ==============================================================================
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
    return f"pbkdf2_sha256$200000${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash or "$" not in stored_hash:
        return False
    try:
        algo, iterations_str, salt, hex_digest = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            int(iterations_str)
        )
        return secrets.compare_digest(dk.hex(), hex_digest)
    except Exception:
        return False


def generate_api_key() -> tuple[str, str, str]:
    """Returns (raw_api_key, prefix_for_display, sha256_hash_for_db)."""
    raw_key = f"nxk_{secrets.token_urlsafe(32)}"
    prefix = raw_key[:12]
    key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    return raw_key, prefix, key_hash


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.strip().encode("utf-8")).hexdigest()


def create_access_token(user_id: int, username: str, role: str, expires_hours: int = 24) -> str:
    payload = {
        "sub": user_id,
        "username": username,
        "role": role,
        "exp": int(time.time()) + (expires_hours * 3600),
    }
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8").rstrip("=")
    sig = hmac.new(
        settings.AUTH_SECRET_KEY.encode("utf-8"),
        payload_b64.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_access_token(token: str) -> Optional[dict]:
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig = token.split(".", 1)
        expected_sig = hmac.new(
            settings.AUTH_SECRET_KEY.encode("utf-8"),
            payload_b64.encode("utf-8"),
            hashlib.sha256
        ).hexdigest()
        if not secrets.compare_digest(sig, expected_sig):
            return None
        padding = "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64 + padding).decode("utf-8"))
        if payload.get("exp", 0) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


# ==============================================================================
# 3. ROLE-BASED ACCESS CONTROL (RBAC) MATRIX & DEPENDENCIES
# ==============================================================================
ROLE_PERMISSIONS: dict[str, Set[str]] = {
    "admin": {
        "view",
        "operate",
        "manage_jobs",
        "manage_customers",
        "manage_queues",
        "manage_holidays",
        "manage_variables",
        "use_credentials",
        "manage_credentials",
        "reveal_credentials",
        "rotate_passwords",
        "manage_users",
        "view_audit",
    },
    "operator": {
        "view",
        "operate",
        "manage_jobs",
        "manage_customers",
        "manage_queues",
        "manage_holidays",
        "manage_variables",
        "use_credentials",
    },
    "credential_rotator": {
        "rotate_passwords",
    },
    "viewer": {
        "view",
    },
}


@dataclass
class Principal:
    id: Optional[int]
    username: str
    role: str
    auth_method: str  # "bearer", "api_key", "dev_default"

    def has_permission(self, perm: str) -> bool:
        allowed = ROLE_PERMISSIONS.get(self.role, set())
        return perm in allowed


def is_auth_enforced(db: Session) -> bool:
    if settings.AUTH_REQUIRED:
        return True
    from app.models import SystemState
    row = db.query(SystemState).filter(SystemState.key == "strict_auth_mode").first()
    return bool(row and row.value == "true")


def get_current_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    from app.models import User, ApiKey, utcnow

    # 1. Check X-API-Key header (for automation / external password rotators / CI)
    api_key_header = request.headers.get("X-API-Key")
    if api_key_header:
        hashed = hash_api_key(api_key_header)
        key_rec = db.query(ApiKey).filter(ApiKey.key_hash == hashed, ApiKey.is_active == True).first()
        if not key_rec:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked API key.")
        if key_rec.expires_at and key_rec.expires_at < utcnow():
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="API key has expired.")
        key_rec.last_used_at = utcnow()
        db.commit()
        return Principal(
            id=key_rec.id,
            username=f"apikey:{key_rec.name}",
            role=key_rec.role,
            auth_method="api_key"
        )

    # 2. Check Authorization: Bearer <token>
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        payload = verify_access_token(token)
        if not payload:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session token.")
        user = db.query(User).filter(User.id == payload.get("sub"), User.is_active == True).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account disabled or not found.")
        return Principal(
            id=user.id,
            username=user.username,
            role=user.role,
            auth_method="bearer"
        )

    # 3. Check if strict authentication is enforced
    force_header = request.headers.get("X-Require-Auth", "").lower() in ("true", "1", "yes")
    if is_auth_enforced(db) or force_header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Sign in via /api/auth/login or supply an X-API-Key header."
        )

    # 4. Development convenience fallback when AUTH_REQUIRED=false and no token supplied
    return Principal(id=1, username="admin (unauthenticated-dev)", role="admin", auth_method="dev_default")


def require_permission(permission: str):
    def _dependency(principal: Principal = Depends(get_current_principal)) -> Principal:
        if not principal.has_permission(permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: role '{principal.role}' lacks required permission '{permission}'."
            )
        return principal
    return _dependency


def log_audit_event(
    db: Session,
    principal: Optional[Principal],
    action: str,
    target_type: str,
    target_name: Optional[str] = None,
    details: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> None:
    from app.models import AuditLog
    entry = AuditLog(
        actor=principal.username if principal else "system",
        actor_role=principal.role if principal else "system",
        action=action,
        target_type=target_type,
        target_name=target_name,
        details=details,
        ip_address=ip_address,
    )
    db.add(entry)
    db.commit()
