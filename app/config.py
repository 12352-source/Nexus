import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Base paths
APP_DIR = Path(__file__).resolve().parent
PROJECT_DIR = APP_DIR.parent
ENV_FILE = PROJECT_DIR / ".env"

if ENV_FILE.exists():
    load_dotenv(ENV_FILE)
else:
    load_dotenv()


def _resolve_database_url() -> str:
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        return f"sqlite:///{(PROJECT_DIR / 'scheduler.db').as_posix()}"
    if raw.startswith("sqlite:///") and not raw.startswith("sqlite:///:memory:"):
        rel_part = raw[len("sqlite:///"):]
        p = Path(rel_part)
        if not p.is_absolute():
            return f"sqlite:///{(PROJECT_DIR / p).resolve().as_posix()}"
    return raw


class Settings:
    # Project & Server
    APP_NAME: str = os.getenv("APP_NAME", "NexusOrchestrator")
    APP_ENV: str = os.getenv("APP_ENV", "development")
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8080"))
    DEBUG: bool = os.getenv("DEBUG", "false").lower() in ("true", "1", "yes")
    SSL_CERTFILE: str = os.getenv("SSL_CERTFILE", "").strip()
    SSL_KEYFILE: str = os.getenv("SSL_KEYFILE", "").strip()

    # Database
    # Recommended for production: postgresql://user:password@host:5432/dbname
    # Supports Google Cloud SQL: postgresql+psycopg2://user:password@/dbname?host=/cloudsql/INSTANCE_CONNECTION_NAME
    DATABASE_URL: str = _resolve_database_url()

    # Directories
    SCRIPTS_DIR: Path = Path(os.getenv("SCRIPTS_DIR", str(PROJECT_DIR / "scripts")))
    TEMP_DIR: Path = Path(os.getenv("TEMP_DIR", str(PROJECT_DIR / "temp")))

    # Execution paths
    POWERSHELL_PATH: str = os.getenv("POWERSHELL_PATH", "")
    PYTHON_PATH: str = os.getenv("PYTHON_PATH", sys.executable)
    BASH_PATH: str = os.getenv("BASH_PATH", "")
    PERL_PATH: str = os.getenv("PERL_PATH", "")
    WINSCP_PATH: str = os.getenv("WINSCP_PATH", "")

    # Security, Credential Encryption & RBAC
    ENCRYPTION_MASTER_KEY: str = os.getenv("ENCRYPTION_MASTER_KEY", "")
    MASTER_KEY_FILE: Path = PROJECT_DIR / ".master.key"
    AUTH_SECRET_KEY: str = os.getenv("AUTH_SECRET_KEY", "nexus-orchestrator-hmac-signing-key-change-in-prod")
    AUTH_REQUIRED: bool = os.getenv("AUTH_REQUIRED", "false").lower() in ("true", "1", "yes")
    DEFAULT_ADMIN_PASSWORD: str = os.getenv("DEFAULT_ADMIN_PASSWORD", "Admin123!")
    AGENT_SHARED_SECRET: str = os.getenv("AGENT_SHARED_SECRET", "nexus-remote-agent-secret")

    # Active Directory (Windows Domain / LDAP) & Entra ID / OIDC Single Sign-On
    AD_AUTH_ENABLED: bool = os.getenv("AD_AUTH_ENABLED", "true").lower() in ("true", "1", "yes")
    AD_DEFAULT_DOMAIN: str = os.getenv("AD_DEFAULT_DOMAIN", "").strip()
    AD_LDAP_URL: str = os.getenv("AD_LDAP_URL", "").strip()
    AD_AUTO_PROVISION_DEFAULT_ROLE: str = os.getenv("AD_AUTO_PROVISION_DEFAULT_ROLE", "").strip().lower()
    OIDC_ENABLED: bool = os.getenv("OIDC_ENABLED", "false").lower() in ("true", "1", "yes")
    OIDC_ISSUER_URL: str = os.getenv("OIDC_ISSUER_URL", "").strip()
    OIDC_CLIENT_ID: str = os.getenv("OIDC_CLIENT_ID", "").strip()
    OIDC_CLIENT_SECRET: str = os.getenv("OIDC_CLIENT_SECRET", "").strip()
    OIDC_REDIRECT_URI: str = os.getenv("OIDC_REDIRECT_URI", "").strip()

    # Scheduler & Execution Log Retention settings
    SCHEDULER_CHECK_INTERVAL_SECONDS: int = int(os.getenv("SCHEDULER_CHECK_INTERVAL_SECONDS", "5"))
    MAX_CONCURRENT_JOBS: int = int(os.getenv("MAX_CONCURRENT_JOBS", "10"))
    DEFAULT_JOB_TIMEOUT_SECONDS: int = int(os.getenv("DEFAULT_JOB_TIMEOUT_SECONDS", "3600"))
    MISFIRE_THRESHOLD_SECONDS: int = int(os.getenv("MISFIRE_THRESHOLD_SECONDS", "30"))
    # Default log retention (overridable per Client Folder and per Job; 0 = keep unlimited)
    LOG_RETENTION_DAYS: int = max(0, int(os.getenv("LOG_RETENTION_DAYS", "30")))
    LOG_RETENTION_MAX_RUNS_PER_JOB: int = max(0, int(os.getenv("LOG_RETENTION_MAX_RUNS_PER_JOB", "200")))

    # SMTP / Job Error Email Alerting Settings
    SMTP_ENABLED: bool = os.getenv("SMTP_ENABLED", "true").lower() in ("true", "1", "yes")
    SMTP_HOST: str = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "25"))
    SMTP_FROM: str = os.getenv("SMTP_FROM", "nexus-alerts@localhost").strip()
    SMTP_USERNAME: str = os.getenv("SMTP_USERNAME", "").strip()
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    # Optional: name of a Credential in the Encrypted Vault to use for SMTP auth instead of plaintext .env
    SMTP_CREDENTIAL_NAME: str = os.getenv("SMTP_CREDENTIAL_NAME", "").strip()
    SMTP_USE_TLS: bool = os.getenv("SMTP_USE_TLS", "false").lower() in ("true", "1", "yes")
    SMTP_USE_SSL: bool = os.getenv("SMTP_USE_SSL", "false").lower() in ("true", "1", "yes")
    SMTP_VERIFY_CERT: bool = os.getenv("SMTP_VERIFY_CERT", "false").lower() in ("true", "1", "yes")
    SMTP_TIMEOUT_SECONDS: int = int(os.getenv("SMTP_TIMEOUT_SECONDS", "15"))
    SMTP_FALLBACK_TO: str = os.getenv("SMTP_FALLBACK_TO", "").strip()
    SMTP_ALERT_ON_EACH_RETRY: bool = os.getenv("SMTP_ALERT_ON_EACH_RETRY", "false").lower() in ("true", "1", "yes")
    DASHBOARD_BASE_URL: str = os.getenv("DASHBOARD_BASE_URL", "").strip()

    # SMS / Text Message Error Alerting Settings (Twilio, REST Webhook, or Carrier Email-to-SMS Gateway)
    SMS_ENABLED: bool = os.getenv("SMS_ENABLED", "true").lower() in ("true", "1", "yes")
    # SMS_PROVIDER: 'twilio', 'webhook', or 'smtp_gateway'
    SMS_PROVIDER: str = os.getenv("SMS_PROVIDER", "twilio").strip().lower()
    SMS_TWILIO_ACCOUNT_SID: str = os.getenv("SMS_TWILIO_ACCOUNT_SID", "").strip()
    SMS_TWILIO_AUTH_TOKEN: str = os.getenv("SMS_TWILIO_AUTH_TOKEN", "")
    SMS_TWILIO_FROM: str = os.getenv("SMS_TWILIO_FROM", "").strip()
    SMS_WEBHOOK_URL: str = os.getenv("SMS_WEBHOOK_URL", "").strip()
    SMS_WEBHOOK_TOKEN: str = os.getenv("SMS_WEBHOOK_TOKEN", "")
    SMS_GATEWAY_DOMAIN: str = os.getenv("SMS_GATEWAY_DOMAIN", "").strip()
    # Optional: name of a Credential in the Encrypted Vault storing SMS API credentials (default 'SMS_GATEWAY')
    SMS_CREDENTIAL_NAME: str = os.getenv("SMS_CREDENTIAL_NAME", "").strip()
    SMS_FALLBACK_TO: str = os.getenv("SMS_FALLBACK_TO", "").strip()
    SMS_TIMEOUT_SECONDS: int = int(os.getenv("SMS_TIMEOUT_SECONDS", "15"))

    @property
    def is_smtp_configured(self) -> bool:
        return bool(self.SMTP_ENABLED and self.SMTP_HOST)

    @property
    def is_postgres(self) -> bool:
        return self.DATABASE_URL.startswith("postgresql") or self.DATABASE_URL.startswith("postgres")


settings = Settings()
settings.SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
settings.TEMP_DIR.mkdir(parents=True, exist_ok=True)
