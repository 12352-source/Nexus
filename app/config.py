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


class Settings:
    # Project & Server
    APP_NAME: str = os.getenv("APP_NAME", "Cloud Job Scheduler")
    APP_ENV: str = os.getenv("APP_ENV", "development")
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8080"))
    DEBUG: bool = os.getenv("DEBUG", "false").lower() in ("true", "1", "yes")

    # Database
    # Recommended for production: postgresql://user:password@host:5432/dbname
    # Supports Google Cloud SQL: postgresql+psycopg2://user:password@/dbname?host=/cloudsql/INSTANCE_CONNECTION_NAME
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL", 
        f"sqlite:///{PROJECT_DIR / 'scheduler.db'}"
    )

    # Directories
    SCRIPTS_DIR: Path = Path(os.getenv("SCRIPTS_DIR", str(PROJECT_DIR / "scripts")))
    TEMP_DIR: Path = Path(os.getenv("TEMP_DIR", str(PROJECT_DIR / "temp")))

    # Execution paths
    POWERSHELL_PATH: str = os.getenv("POWERSHELL_PATH", "")
    PYTHON_PATH: str = os.getenv("PYTHON_PATH", sys.executable)

    # Scheduler settings
    SCHEDULER_CHECK_INTERVAL_SECONDS: int = int(os.getenv("SCHEDULER_CHECK_INTERVAL_SECONDS", "5"))
    MAX_CONCURRENT_JOBS: int = int(os.getenv("MAX_CONCURRENT_JOBS", "10"))
    DEFAULT_JOB_TIMEOUT_SECONDS: int = int(os.getenv("DEFAULT_JOB_TIMEOUT_SECONDS", "3600"))

    @property
    def is_postgres(self) -> bool:
        return self.DATABASE_URL.startswith("postgresql") or self.DATABASE_URL.startswith("postgres")


settings = Settings()
settings.SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
settings.TEMP_DIR.mkdir(parents=True, exist_ok=True)
