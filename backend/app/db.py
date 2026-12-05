from __future__ import annotations

import sqlite3
from pathlib import Path

from app.config import settings

# Columns added to the `sessions` table via safe repeatable migrations.
_SESSION_MIGRATION_COLUMNS: dict[str, str] = {
    "row_count": "INTEGER",
    "column_count": "INTEGER",
    "sheet_name": "TEXT",
    "sheet_names": "TEXT",
    "file_type": "TEXT",
    "file_size_bytes": "INTEGER",
    "encoding": "TEXT",
    "delimiter": "TEXT",
    "warnings": "TEXT",
    "profile_json": "TEXT",
}


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    """
    Open a connection to the SQLite database.

    Setting `row_factory = sqlite3.Row` lets you read query results by column name
    (like a dict, e.g. `row["filename"]`) instead of only by position (`row[1]`).
    The caller should close the connection when done.
    """
    target_path = db_path or settings.DB_PATH
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str | None = None) -> None:
    """
    Create all database tables and safely add any missing columns.

    Safe to call repeatedly on every startup: existing rows are preserved and
    `ALTER TABLE` only runs for columns not yet present on `sessions`.
    """
    target_path = db_path or settings.DB_PATH
    Path(target_path).parent.mkdir(parents=True, exist_ok=True)

    conn = get_connection(target_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                filename TEXT,
                created_at TEXT,
                status TEXT
            )
            """
        )

        # Safely migrate `sessions` columns without touching existing data.
        existing_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(sessions)").fetchall()
        }
        for col_name, col_type in _SESSION_MIGRATION_COLUMNS.items():
            if col_name not in existing_columns:
                conn.execute(f"ALTER TABLE sessions ADD COLUMN {col_name} {col_type}")

        # Phase 4A workflow state tables.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS issues (
                session_id TEXT NOT NULL,
                issue_id TEXT NOT NULL,
                json TEXT NOT NULL,
                PRIMARY KEY (session_id, issue_id)
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS operations (
                session_id TEXT NOT NULL,
                operation_id TEXT NOT NULL,
                position INTEGER NOT NULL,
                status TEXT NOT NULL,
                json TEXT NOT NULL,
                PRIMARY KEY (session_id, operation_id)
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS quality_snapshots (
                session_id TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('before', 'after')),
                json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (session_id, kind)
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_entries (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                timestamp TEXT NOT NULL,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                details TEXT NOT NULL,
                rationale TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                entry_hash TEXT NOT NULL,
                UNIQUE (session_id, seq)
            )
            """
        )

        conn.commit()
    finally:
        # In Python's sqlite3, `with conn:` only commits/rolls back; it does not close the connection.
        conn.close()
