import logging
from contextlib import contextmanager
from typing import Generator
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker, Session
from app.config import settings

logger = logging.getLogger("scheduler.database")

# Connect args depending on database dialect
connect_args = {}
if "sqlite" in settings.DATABASE_URL:
    connect_args["check_same_thread"] = False

# Create engine
engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_size=10 if settings.is_postgres else 5,
    max_overflow=20 if settings.is_postgres else 10,
    connect_args=connect_args,
    echo=False
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency for database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def get_db_context() -> Generator[Session, None, None]:
    """Context manager for database sessions outside of request lifecycle."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db() -> None:
    """Initialize database schemas/tables and apply automatic column migrations."""
    try:
        from app import models  # noqa: F401
        logger.info(f"Connecting to database ({'PostgreSQL' if settings.is_postgres else 'SQLite'})...")
        Base.metadata.create_all(bind=engine)

        # Automatic schema column migration helper
        with engine.connect() as conn:
            # Check existing columns in jobs
            if not settings.is_postgres:
                res = conn.exec_driver_sql("PRAGMA table_info(jobs)").fetchall()
                col_names = [r[1] for r in res]
                if "watch_folder" not in col_names:
                    conn.exec_driver_sql("ALTER TABLE jobs ADD COLUMN watch_folder VARCHAR(500)")
                if "watch_pattern" not in col_names:
                    conn.exec_driver_sql("ALTER TABLE jobs ADD COLUMN watch_pattern VARCHAR(100)")
                if "watch_action" not in col_names:
                    conn.exec_driver_sql("ALTER TABLE jobs ADD COLUMN watch_action VARCHAR(50) DEFAULT 'none'")
                if "archive_folder" not in col_names:
                    conn.exec_driver_sql("ALTER TABLE jobs ADD COLUMN archive_folder VARCHAR(500)")
                
                res_runs = conn.exec_driver_sql("PRAGMA table_info(job_runs)").fetchall()
                run_cols = [r[1] for r in res_runs]
                if "triggered_file" not in run_cols:
                    conn.exec_driver_sql("ALTER TABLE job_runs ADD COLUMN triggered_file VARCHAR(500)")
                conn.commit()
            else:
                conn.exec_driver_sql("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS watch_folder VARCHAR(500)")
                conn.exec_driver_sql("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS watch_pattern VARCHAR(100)")
                conn.exec_driver_sql("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS watch_action VARCHAR(50) DEFAULT 'none'")
                conn.exec_driver_sql("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS archive_folder VARCHAR(500)")
                conn.exec_driver_sql("ALTER TABLE job_runs ADD COLUMN IF NOT EXISTS triggered_file VARCHAR(500)")
                conn.commit()

        logger.info("Database tables and columns verified successfully.")
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")
        raise
