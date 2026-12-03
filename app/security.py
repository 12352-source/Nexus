import base64
import ctypes
from dataclasses import dataclass
import hashlib
import hmac
import json
import logging
import os
import platform
import secrets
import sys
import time
from typing import Optional, Set, Tuple

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db

logger = logging.getLogger("scheduler.security")

IS_WINDOWS = platform.system().lower() == "windows"
ENVELOPE_PREFIX = "v2:aes256gcm:"
DPAPI_PREFIX = "dpapi:"
PBKDF2_ITERATIONS = 600_000

_KEK_WRAP_AAD = b"nexus:v2:aes256gcm:kek-wrap"
_PAYLOAD_AAD = b"nexus:v2:aes256gcm:payload"
_DPAPI_ENTROPY = b"NexusOrchestrator-MasterKey-Entropy-v2"


# ==============================================================================
# 1. WINDOWS DPAPI MASTER KEY PROTECTION (Crypt32.dll Machine-Bound Wrapping)
# ==============================================================================
def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64u_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    decoded = base64.urlsafe_b64decode((text + pad).encode("ascii"))
    # Enforce canonical RFC 4648 §3.5 base64url encoding (rejects mutated trailing padding bits)
    if _b64u_encode(decoded) != text.rstrip("="):
        raise ValueError("Non-canonical base64url token")
    return decoded


if IS_WINDOWS:
    from ctypes import wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32

    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptProtectData.restype = wintypes.BOOL

    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL

    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p

    _CRYPTPROTECT_UI_FORBIDDEN = 0x01
    _CRYPTPROTECT_LOCAL_MACHINE = 0x04


def dpapi_protect_bytes(raw_bytes: bytes) -> str:
    """Wraps raw master-key bytes with Windows Machine-Scope DPAPI ('dpapi:<base64>')."""
    if not IS_WINDOWS:
        raise RuntimeError("Windows DPAPI is only available on Windows hosts.")

    in_buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
    in_blob = _DATA_BLOB(len(raw_bytes), in_buf)

    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))
    ent_blob = _DATA_BLOB(len(_DPAPI_ENTROPY), ent_buf)

    out_blob = _DATA_BLOB()
    flags = _CRYPTPROTECT_UI_FORBIDDEN | _CRYPTPROTECT_LOCAL_MACHINE
    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "NexusOrchestrator Vault Master Key",
        ctypes.byref(ent_blob),
        None,
        None,
        flags,
        ctypes.byref(out_blob),
    )
    if not ok:
        err = ctypes.get_last_error()
        raise RuntimeError(f"Windows DPAPI CryptProtectData failed (error={err})")

    try:
        protected = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return f"{DPAPI_PREFIX}{_b64u_encode(protected)}"
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def dpapi_unprotect_bytes(token: str) -> bytes:
    """Unwraps a 'dpapi:<base64>' master-key token using Windows DPAPI."""
    if not IS_WINDOWS:
        raise RuntimeError("Cannot unwrap a 'dpapi:' master key on a non-Windows OS.")

    encoded = token[len(DPAPI_PREFIX):].strip()
    enc_bytes = _b64u_decode(encoded)

    in_buf = ctypes.create_string_buffer(enc_bytes, len(enc_bytes))
    in_blob = _DATA_BLOB(len(enc_bytes), in_buf)

    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))
    ent_blob = _DATA_BLOB(len(_DPAPI_ENTROPY), ent_buf)

    out_blob = _DATA_BLOB()
    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err = ctypes.get_last_error()
        raise RuntimeError(
            f"Windows DPAPI CryptUnprotectData failed (error={err}). "
            "DPAPI keys can only be unwrapped on the Windows Server that protected them."
        )

    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


# ==============================================================================
# 2. CREDENTIAL VAULT CRYPTOGRAPHY (AES-256-GCM ENVELOPE + LEGACY FERNET V1)
# ==============================================================================
class CredentialVaultCrypto:
    """
    Enterprise Authenticated Envelope Encryption for secrets stored at rest:
      - Cipher        : AES-256-GCM (NIST SP 800-38D / CNSA 2.0 256-bit AEAD)
      - Architecture  : Per-secret random 256-bit Data Encryption Key (DEK) + 96-bit nonce,
                        wrapped by a 256-bit Key Encryption Key (KEK) derived via HKDF-SHA512.
      - Key Protection: Windows DPAPI (Crypt32 Machine-Bound) for on-disk master keys on Windows,
                        plus full support for DPAPI-wrapped or raw ENCRYPTION_MASTER_KEY in .env.
      - Compatibility : Transparently decrypts legacy v1 Fernet tokens ('gAAAAA...') for zero-downtime upgrades.
    """

    def __init__(self):
        self._kek_aesgcm: Optional[AESGCM] = None
        self._legacy_fernet: Optional[Fernet] = None
        self._key_protection_mode: str = "Uninitialized"

    def reset_cache(self) -> None:
        self._kek_aesgcm = None
        self._legacy_fernet = None
        self._key_protection_mode = "Uninitialized"

    @property
    def key_protection_mode(self) -> str:
        self._ensure_initialized()
        return self._key_protection_mode

    def _parse_master_material(self, raw_str: str, source_label: str) -> Tuple[bytes, bytes, str]:
        """
        Returns (master_32_bytes, fernet_b64_key_44_bytes, protection_mode_description).
        Preserves exact compatibility with existing 44-char Fernet base64 keys while feeding
        full 256-bit entropy into HKDF-SHA512 for AES-256-GCM envelope encryption.
        """
        cleaned = raw_str.strip()
        is_dpapi = False
        if cleaned.lower().startswith(DPAPI_PREFIX):
            unwrapped = dpapi_unprotect_bytes(cleaned)
            is_dpapi = True
            # Check if unwrapped bytes were a 44-byte Fernet base64 string or raw 32-byte key
            if len(unwrapped) == 32:
                return unwrapped, base64.urlsafe_b64encode(unwrapped), f"Windows DPAPI ({source_label})"
            cleaned = unwrapped.decode("utf-8").strip()

        # Check if cleaned is a valid 32-byte urlsafe-base64 key (standard 44-char Fernet key)
        try:
            fernet_test = Fernet(cleaned.encode("utf-8"))
            _ = fernet_test
            raw_32 = base64.urlsafe_b64decode(cleaned.encode("utf-8"))
            mode = f"Windows DPAPI ({source_label})" if is_dpapi else f"{source_label} (256-bit Master Key)"
            return raw_32, cleaned.encode("utf-8"), mode
        except Exception:
            # Arbitrary passphrase -> derive 256-bit key via 600k-iteration PBKDF2-HMAC-SHA512 (keep legacy 200k Fernet for v1 compat)
            legacy_kdf = PBKDF2HMAC(
                algorithm=hashes.SHA256(),
                length=32,
                salt=b"nexus-orchestrator-vault-kdf-salt",
                iterations=200_000,
            )
            legacy_b64 = base64.urlsafe_b64encode(legacy_kdf.derive(cleaned.encode("utf-8")))

            v2_kdf = PBKDF2HMAC(
                algorithm=hashes.SHA512(),
                length=32,
                salt=b"nexus-orchestrator-vault-kdf-v2-sha512",
                iterations=PBKDF2_ITERATIONS,
            )
            master_32 = v2_kdf.derive(cleaned.encode("utf-8"))
            mode = f"Windows DPAPI ({source_label})" if is_dpapi else f"{source_label} (PBKDF2-SHA512 Derived)"
            return master_32, legacy_b64, mode

    def _ensure_initialized(self) -> None:
        if self._kek_aesgcm is not None and self._legacy_fernet is not None:
            return

        raw_env_key = (settings.ENCRYPTION_MASTER_KEY or "").strip()
        if raw_env_key:
            master_32, legacy_b64, mode = self._parse_master_material(raw_env_key, "ENV Master Key")
        else:
            key_file = settings.MASTER_KEY_FILE
            if key_file.exists():
                stored_text = key_file.read_text(encoding="utf-8").strip()
                master_32, legacy_b64, mode = self._parse_master_material(stored_text, ".master.key")
                # Auto-upgrade plaintext .master.key on Windows to DPAPI machine-bound protection!
                if IS_WINDOWS and not stored_text.lower().startswith(DPAPI_PREFIX):
                    try:
                        dpapi_token = dpapi_protect_bytes(stored_text.encode("utf-8"))
                        key_file.write_text(dpapi_token, encoding="utf-8")
                        mode = "Windows DPAPI (.master.key)"
                        logger.info("Upgraded on-disk .master.key to Windows DPAPI machine-bound encryption.")
                    except Exception as dp_err:
                        logger.warning(f"Could not apply Windows DPAPI wrapper to .master.key: {dp_err}")
            else:
                raw_32 = secrets.token_bytes(32)
                legacy_b64 = base64.urlsafe_b64encode(raw_32)
                master_32 = raw_32
                if IS_WINDOWS:
                    dpapi_token = dpapi_protect_bytes(legacy_b64)
                    key_file.write_text(dpapi_token, encoding="utf-8")
                    mode = "Windows DPAPI (.master.key)"
                else:
                    key_file.write_bytes(legacy_b64)
                    try:
                        os.chmod(key_file, 0o600)
                    except Exception:
                        pass
                    mode = "Local Keyring (.master.key 0600)"
                logger.info(f"Generated new 256-bit Credential Vault Master Key ({mode}) at {key_file}")

        # Derive dedicated 256-bit Key Encryption Key (KEK) using NIST SP 800-56C HKDF-SHA512
        hkdf = HKDF(
            algorithm=hashes.SHA512(),
            length=32,
            salt=b"nexus-orchestrator-hkdf-sha512-salt-v2",
            info=b"nexus-orchestrator-vault-kek-aes256gcm-v2",
        )
        kek_bytes = hkdf.derive(master_32)
        self._kek_aesgcm = AESGCM(kek_bytes)
        self._legacy_fernet = Fernet(legacy_b64)
        self._key_protection_mode = mode

    def is_current_format(self, ciphertext: Optional[str]) -> bool:
        return bool(ciphertext and ciphertext.startswith(ENVELOPE_PREFIX))

    def encrypt_secret(self, plaintext: Optional[str]) -> Optional[str]:
        """
        Encrypts a secret using AES-256-GCM Envelope Encryption:
          1. Generates a unique random 256-bit Data Encryption Key (DEK) & 96-bit data nonce.
          2. Encrypts plaintext with AES-256-GCM(DEK).
          3. Wraps DEK with AES-256-GCM(KEK) using a fresh 96-bit wrap nonce.
        """
        if plaintext is None or plaintext == "":
            return None
        self._ensure_initialized()
        assert self._kek_aesgcm is not None

        dek = secrets.token_bytes(32)
        data_nonce = secrets.token_bytes(12)
        wrap_nonce = secrets.token_bytes(12)

        data_cipher = AESGCM(dek).encrypt(data_nonce, plaintext.encode("utf-8"), _PAYLOAD_AAD)
        wrapped_dek = self._kek_aesgcm.encrypt(wrap_nonce, dek, _KEK_WRAP_AAD)

        return (
            f"{ENVELOPE_PREFIX}"
            f"{_b64u_encode(wrap_nonce)}."
            f"{_b64u_encode(wrapped_dek)}."
            f"{_b64u_encode(data_nonce)}."
            f"{_b64u_encode(data_cipher)}"
        )

    def decrypt_secret(self, ciphertext: Optional[str]) -> Optional[str]:
        """Decrypts v2 AES-256-GCM envelope tokens (and legacy v1 Fernet tokens transparently)."""
        if not ciphertext:
            return None
        self._ensure_initialized()
        assert self._kek_aesgcm is not None and self._legacy_fernet is not None

        if ciphertext.startswith(ENVELOPE_PREFIX):
            body = ciphertext[len(ENVELOPE_PREFIX):]
            parts = body.split(".")
            if len(parts) != 4:
                raise ValueError("Malformed AES-256-GCM envelope token.")
            try:
                wrap_nonce = _b64u_decode(parts[0])
                wrapped_dek = _b64u_decode(parts[1])
                data_nonce = _b64u_decode(parts[2])
                data_cipher = _b64u_decode(parts[3])

                dek = self._kek_aesgcm.decrypt(wrap_nonce, wrapped_dek, _KEK_WRAP_AAD)
                plain_bytes = AESGCM(dek).decrypt(data_nonce, data_cipher, _PAYLOAD_AAD)
                return plain_bytes.decode("utf-8")
            except Exception as exc:
                logger.error("AES-256-GCM authentication or decryption failed (tampered ciphertext or wrong master key).")
                raise ValueError("Unable to authenticate/decrypt secret with current encryption master key.") from exc

        # Fallback: Legacy v1 Fernet token ('gAAAAA...')
        try:
            plain = self._legacy_fernet.decrypt(ciphertext.encode("utf-8"))
            return plain.decode("utf-8")
        except InvalidToken as exc:
            logger.error("Failed to decrypt legacy Fernet secret: Invalid master key or corrupted token.")
            raise ValueError("Unable to decrypt secret with current encryption master key.") from exc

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
# 3. PASSWORD HASHING (600,000 PBKDF2-HMAC-SHA256) & HMAC-SHA512 TOKENS
# ==============================================================================
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def password_needs_rehash(stored_hash: str) -> bool:
    try:
        algo, iterations_str, _, _ = stored_hash.split("$", 3)
        return algo != "pbkdf2_sha256" or int(iterations_str) < PBKDF2_ITERATIONS
    except Exception:
        return True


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
            int(iterations_str),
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
        "alg": "HS512",
        "exp": int(time.time()) + (expires_hours * 3600),
    }
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8").rstrip("=")
    sig = hmac.new(
        settings.AUTH_SECRET_KEY.encode("utf-8"),
        payload_b64.encode("utf-8"),
        hashlib.sha512,
    ).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_access_token(token: str) -> Optional[dict]:
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig = token.split(".", 1)
        # Support HMAC-SHA512 (128 hex chars) and legacy HMAC-SHA256 (64 hex chars) during rollout
        digest_mod = hashlib.sha512 if len(sig) == 128 else hashlib.sha256
        expected_sig = hmac.new(
            settings.AUTH_SECRET_KEY.encode("utf-8"),
            payload_b64.encode("utf-8"),
            digest_mod,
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
# 4. ROLE-BASED ACCESS CONTROL (RBAC) MATRIX & DEPENDENCIES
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
            auth_method="api_key",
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
            auth_method="bearer",
        )

    # 3. Check if strict authentication is enforced
    force_header = request.headers.get("X-Require-Auth", "").lower() in ("true", "1", "yes")
    if is_auth_enforced(db) or force_header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Sign in via /api/auth/login or supply an X-API-Key header.",
        )

    # 4. Development convenience fallback when AUTH_REQUIRED=false and no token supplied
    return Principal(id=1, username="admin (unauthenticated-dev)", role="admin", auth_method="dev_default")


def require_permission(permission: str):
    def _dependency(principal: Principal = Depends(get_current_principal)) -> Principal:
        if not principal.has_permission(permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: role '{principal.role}' lacks required permission '{permission}'.",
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


def wrap_env_master_key_with_dpapi() -> str:
    """
    Utility for Windows Server administrators: converts an existing plaintext ENCRYPTION_MASTER_KEY
    inside .env into a machine-bound 'dpapi:...' token in-place (creating no break in decryption).
    """
    if not IS_WINDOWS:
        raise RuntimeError("Windows DPAPI wrapping is only supported on Windows.")
    env_path = settings.ENV_FILE if hasattr(settings, "ENV_FILE") else (settings.PROJECT_DIR / ".env")
    if not env_path.exists():
        raise FileNotFoundError(f"No .env file found at {env_path}")

    lines = env_path.read_text(encoding="utf-8").splitlines()
    updated = False
    new_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("ENCRYPTION_MASTER_KEY="):
            val = stripped.split("=", 1)[1].strip()
            if val and not val.lower().startswith(DPAPI_PREFIX):
                dpapi_val = dpapi_protect_bytes(val.encode("utf-8"))
                new_lines.append(f"ENCRYPTION_MASTER_KEY={dpapi_val}")
                os.environ["ENCRYPTION_MASTER_KEY"] = dpapi_val
                settings.ENCRYPTION_MASTER_KEY = dpapi_val
                vault_crypto.reset_cache()
                updated = True
                continue
        new_lines.append(line)

    if updated:
        env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        return "Wrapped ENCRYPTION_MASTER_KEY in .env with Windows DPAPI (machine-bound)."
    return "ENCRYPTION_MASTER_KEY in .env is already DPAPI-protected or unset (using DPAPI .master.key)."


if __name__ == "__main__":
    if "--wrap-env-key" in sys.argv:
        print(wrap_env_master_key_with_dpapi())
