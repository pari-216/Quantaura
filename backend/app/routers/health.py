from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter

from app.config import settings
from app.db import get_connection

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> dict[str, str]:
    """
    Health check endpoint used to verify the API and SQLite database are responsive.
    If the database check fails, returns `"database": "error"` instead of raising a 500.
    """
    db_status = "ok"
    conn = None
    try:
        conn = get_connection()
        conn.execute("SELECT 1").fetchone()
    except Exception:
        db_status = "error"
    finally:
        if conn is not None:
            conn.close()

    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "time": datetime.now(timezone.utc).isoformat(),
        "database": db_status,
    }
