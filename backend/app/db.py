from __future__ import annotations

import sqlite3
from pathlib import Path

from app.config import settings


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
    Create the initial database schema if it does not exist yet.

    Safe to call repeatedly on every startup thanks to `CREATE TABLE IF NOT EXISTS`.
    """
    target_path = db_path or settings.DB_PATH
    # Ensure the folder holding the SQLite file exists before connecting.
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
        conn.commit()
    finally:
        # In Python's sqlite3, `with conn:` only commits/rolls back; it does not close the connection.
        conn.close()
