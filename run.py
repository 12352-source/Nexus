import os
import sys
import uvicorn
from app.config import settings

if __name__ == "__main__":
    print("=" * 60)
    print(f" Starting {settings.APP_NAME}")
    print(f" Environment : {settings.APP_ENV}")
    print(f" Database    : {'PostgreSQL' if settings.is_postgres else 'SQLite'}")
    print(f" Listening on: http://{settings.HOST}:{settings.PORT}")
    print(f" Docs available at: http://{settings.HOST}:{settings.PORT}/docs")
    print("=" * 60)

    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
        log_level="info" if not settings.DEBUG else "debug"
    )
