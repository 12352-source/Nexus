import logging
from logging.handlers import RotatingFileHandler
import os
import sys

# Ensure working directory and import path are always anchored to the project root
# (fixes Windows Server 2016 Task Scheduler / Session 0 CWD=System32 quirk)
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(PROJECT_ROOT)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Ensure UTF-8 stdout/stderr in headless Windows Session 0
for stream_name in ("stdout", "stderr"):
    stream = getattr(sys, stream_name, None)
    if stream and hasattr(stream, "reconfigure"):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

# Always write startup & runtime logs to logs/nexus_server.log for easy troubleshooting
LOG_DIR = os.path.join(PROJECT_ROOT, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
file_handler = RotatingFileHandler(
    os.path.join(LOG_DIR, "nexus_server.log"),
    maxBytes=10 * 1024 * 1024,
    backupCount=3,
    encoding="utf-8",
)
file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
logging.getLogger().addHandler(file_handler)

import uvicorn
from app.config import settings

if __name__ == "__main__":
    ssl_cert = settings.SSL_CERTFILE or None
    ssl_key = settings.SSL_KEYFILE or None
    if ssl_cert and not os.path.isabs(ssl_cert):
        ssl_cert = os.path.join(PROJECT_ROOT, ssl_cert)
    if ssl_key and not os.path.isabs(ssl_key):
        ssl_key = os.path.join(PROJECT_ROOT, ssl_key)
    use_https = bool(ssl_cert and ssl_key and os.path.exists(ssl_cert) and os.path.exists(ssl_key))
    scheme = "https" if use_https else "http"

    print("=" * 60)
    print(f" Starting {settings.APP_NAME}")
    print(f" Project Dir : {PROJECT_ROOT}")
    print(f" Environment : {settings.APP_ENV}")
    print(f" Database    : {'PostgreSQL' if settings.is_postgres else 'SQLite'}")
    print(f" Listening on: {scheme}://{settings.HOST}:{settings.PORT}")
    print(f" Docs available at: {scheme}://{settings.HOST}:{settings.PORT}/docs")
    print("=" * 60)

    uvicorn.run(
        "app.main:app",
        app_dir=PROJECT_ROOT,
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
        log_level="info" if not settings.DEBUG else "debug",
        ssl_certfile=ssl_cert if use_https else None,
        ssl_keyfile=ssl_key if use_https else None,
    )
