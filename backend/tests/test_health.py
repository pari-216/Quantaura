from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


def test_health_ok_uses_temp_db(tmp_path, monkeypatch) -> None:
    """Verify GET /api/health returns 200 with status 'ok' and database 'ok'."""
    temp_storage = tmp_path / "storage"
    temp_db = temp_storage / f"test_{settings.APP_NAME.lower()}.db"

    # Override storage/DB paths so tests never create or modify real local data.
    monkeypatch.setattr(settings, "STORAGE_DIR", str(temp_storage))
    monkeypatch.setattr(settings, "DB_PATH", str(temp_db))

    # Entering TestClient as a `with` block triggers FastAPI's lifespan startup hook.
    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"] == "ok"
    assert payload["app"] == settings.APP_NAME
    assert payload["version"] == settings.APP_VERSION
    assert "time" in payload
    assert temp_db.exists()


def test_health_reports_database_error_without_crashing(tmp_path, monkeypatch) -> None:
    """Verify GET /api/health returns database 'error' instead of crashing if DB check fails."""
    temp_storage = tmp_path / "storage"
    temp_db = temp_storage / f"test_{settings.APP_NAME.lower()}.db"

    monkeypatch.setattr(settings, "STORAGE_DIR", str(temp_storage))
    monkeypatch.setattr(settings, "DB_PATH", str(temp_db))

    def broken_connection():
        raise RuntimeError("Simulated database failure")

    with TestClient(app) as client:
        # Patch get_connection inside the health router after startup succeeds.
        monkeypatch.setattr("app.routers.health.get_connection", broken_connection)
        response = client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"] == "error"
