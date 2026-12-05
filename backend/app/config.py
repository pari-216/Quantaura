from __future__ import annotations

import os
from pathlib import Path

# Project root is the `quantaura/` folder (three levels up from `backend/app/config.py`).
# Resolving relative paths against PROJECT_ROOT ensures "backend/storage" points to
# `quantaura/backend/storage` whether you launch the app from `quantaura/` or `quantaura/backend/`.
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def _resolve_path(path_value: str) -> str:
    """Turn a relative path into an absolute path anchored at PROJECT_ROOT."""
    path = Path(path_value)
    if path.is_absolute():
        return str(path)
    return str((PROJECT_ROOT / path).resolve())


class Settings:
    """Application settings loaded from environment variables with safe local defaults."""

    def __init__(self) -> None:
        self.APP_NAME: str = os.getenv("APP_NAME", "Quantaura")
        self.APP_VERSION: str = os.getenv("APP_VERSION", "0.1.0")

        raw_storage_dir = os.getenv("STORAGE_DIR", "backend/storage")
        self.STORAGE_DIR: str = _resolve_path(raw_storage_dir)

        # Default the SQLite database to `quantaura.db` inside STORAGE_DIR unless overridden.
        raw_db_path = os.getenv("DB_PATH")
        if raw_db_path:
            self.DB_PATH: str = _resolve_path(raw_db_path)
        else:
            self.DB_PATH: str = str(Path(self.STORAGE_DIR) / "quantaura.db")

        self.ALLOWED_ORIGINS: str = os.getenv(
            "ALLOWED_ORIGINS",
            "http://localhost:5173,http://localhost:3000",
        )

        # File upload and parsing safety limits (overridable via environment variables).
        self.MAX_UPLOAD_MB: int = int(os.getenv("MAX_UPLOAD_MB", "25"))
        self.MAX_ROWS: int = int(os.getenv("MAX_ROWS", "200000"))
        self.MAX_COLUMNS: int = int(os.getenv("MAX_COLUMNS", "200"))

    @property
    def allowed_origins_list(self) -> list[str]:
        """Split the comma-separated ALLOWED_ORIGINS string into a list for FastAPI CORS."""
        return [
            origin.strip()
            for origin in self.ALLOWED_ORIGINS.split(",")
            if origin.strip()
        ]


# Shared settings instance imported across the backend.
settings = Settings()
