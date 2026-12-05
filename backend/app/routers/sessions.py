from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, File, Header, Query, UploadFile
from fastapi.responses import JSONResponse

from app.db import get_connection
from app.models.common import ErrorResponse, SessionStatus
from app.models.dataset import DataPreview, SessionInfo
from app.services.audit_store import append_entry
from app.services.file_loader import (
    FileLoadError,
    delete_session_files,
    inspect_session_upload,
    load_original_dataframe,
    save_upload,
)
from app.services.store import delete_session_workflow_data

router = APIRouter(tags=["sessions"])

_ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "Invalid file, empty file, or missing header row"},
    404: {"model": ErrorResponse, "description": "Session not found"},
    413: {"model": ErrorResponse, "description": "File too large or exceeds row/column limits"},
    422: {"model": ErrorResponse, "description": "Unreadable or corrupted file"},
}


def _error_response(status_code: int, code: str, message: str, details: dict[str, Any] | None = None) -> JSONResponse:
    """Build a JSONResponse matching our shared ErrorResponse schema."""
    payload = ErrorResponse(code=code, message=message, details=details)
    return JSONResponse(status_code=status_code, content=payload.model_dump())


def _row_to_session_info(row: sqlite3.Row) -> SessionInfo:
    """Convert a SQLite sessions row into a SessionInfo Pydantic model."""
    warnings_raw = row["warnings"]
    sheet_names_raw = row["sheet_names"]
    return SessionInfo(
        id=row["id"],
        filename=row["filename"],
        status=SessionStatus(row["status"]),
        row_count=row["row_count"] or 0,
        column_count=row["column_count"] or 0,
        created_at=row["created_at"],
        warnings=json.loads(warnings_raw) if warnings_raw else [],
        sheet_names=json.loads(sheet_names_raw) if sheet_names_raw else [],
        encoding=row["encoding"],
        delimiter=row["delimiter"],
        file_size_bytes=row["file_size_bytes"],
    )


def _fetch_session_row(session_id: str) -> sqlite3.Row | None:
    """Fetch a single session row from SQLite by ID, or None if missing."""
    conn = get_connection()
    try:
        return conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    finally:
        conn.close()


@router.post(
    "/sessions",
    response_model=SessionInfo,
    responses=_ERROR_RESPONSES,
    description="Upload a CSV or Excel (.xlsx) file, store an immutable original snapshot, and create a session.",
)
async def create_session(
    file: UploadFile = File(..., description="CSV (.csv) or Excel (.xlsx) dataset to upload."),
    x_actor: str | None = Header(default=None, alias="X-Actor", description="Optional actor name for audit logs (defaults to 'user')."),
) -> SessionInfo | JSONResponse:
    display_filename = Path(file.filename or "upload").name
    session_id: str | None = None

    try:
        session_id, _ = await save_upload(file)
        meta = inspect_session_upload(session_id, display_filename=display_filename)
        created_at = datetime.now(timezone.utc).isoformat()

        conn = get_connection()
        try:
            conn.execute(
                """
                INSERT INTO sessions (
                    id, filename, created_at, status,
                    row_count, column_count, sheet_name, sheet_names,
                    file_type, file_size_bytes, encoding, delimiter, warnings
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    meta.display_filename,
                    created_at,
                    SessionStatus.uploaded.value,
                    meta.row_count,
                    meta.column_count,
                    meta.sheet_name,
                    json.dumps(meta.sheet_names),
                    meta.file_type,
                    meta.file_size_bytes,
                    meta.encoding,
                    meta.delimiter,
                    json.dumps(meta.warnings),
                ),
            )
            conn.commit()
        finally:
            conn.close()

        actor = x_actor.strip() if x_actor and x_actor.strip() else "user"
        append_entry(
            session_id=session_id,
            actor=actor,
            action="upload",
            details={
                "filename": meta.display_filename,
                "row_count": meta.row_count,
                "column_count": meta.column_count,
                "file_type": meta.file_type,
            },
            rationale=f"Uploaded '{meta.display_filename}' ({meta.row_count} rows, {meta.column_count} columns).",
        )

        return SessionInfo(
            id=session_id,
            filename=meta.display_filename,
            status=SessionStatus.uploaded,
            row_count=meta.row_count,
            column_count=meta.column_count,
            created_at=created_at,
            warnings=meta.warnings,
            sheet_names=meta.sheet_names,
            encoding=meta.encoding,
            delimiter=meta.delimiter,
            file_size_bytes=meta.file_size_bytes,
        )
    except FileLoadError as exc:
        if session_id is not None:
            delete_session_files(session_id)
        return _error_response(exc.status_code, exc.code, exc.message, exc.details)
    except Exception:
        if session_id is not None:
            delete_session_files(session_id)
        return _error_response(
            422,
            "UPLOAD_FAILED",
            "Could not process the uploaded file. Please check the file and try again.",
        )


@router.get(
    "/sessions",
    response_model=list[SessionInfo],
    description="List all uploaded dataset sessions, newest first.",
)
def list_sessions() -> list[SessionInfo]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM sessions ORDER BY created_at DESC").fetchall()
        return [_row_to_session_info(row) for row in rows]
    finally:
        conn.close()


@router.get(
    "/sessions/{id}",
    response_model=SessionInfo,
    responses={404: _ERROR_RESPONSES[404]},
    description="Fetch metadata for a single dataset session by ID.",
)
def get_session(id: str) -> SessionInfo | JSONResponse:
    row = _fetch_session_row(id)
    if row is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    return _row_to_session_info(row)


@router.get(
    "/sessions/{id}/preview",
    response_model=DataPreview,
    responses={400: _ERROR_RESPONSES[400], 404: _ERROR_RESPONSES[404], 422: _ERROR_RESPONSES[422]},
    description="Return up to `limit` rows of the untouched original file (missing cells are null).",
)
def get_session_preview(
    id: str,
    limit: int = Query(default=50, ge=1, le=500, description="Maximum number of preview rows to return (1 to 500)."),
    sheet: str | None = Query(default=None, description="Optional Excel sheet name (defaults to the first non-empty sheet)."),
) -> DataPreview | JSONResponse:
    row = _fetch_session_row(id)
    if row is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    try:
        df = load_original_dataframe(id, sheet=sheet)
    except FileLoadError as exc:
        return _error_response(exc.status_code, exc.code, exc.message, exc.details)

    preview_df = df.iloc[:limit]
    # Convert missing values (NaN/None) to JSON null while keeping every present value as exact text.
    rows = [
        [None if pd.isna(value) else str(value) for value in record]
        for record in preview_df.itertuples(index=False, name=None)
    ]

    return DataPreview(
        columns=list(df.columns),
        rows=rows,
        total_rows=len(df),
    )


@router.delete(
    "/sessions/{id}",
    response_model=dict[str, Any],
    responses={404: _ERROR_RESPONSES[404]},
    description="Delete a session from the database and remove its stored files from disk.",
)
def delete_session(id: str) -> dict[str, Any] | JSONResponse:
    row = _fetch_session_row(id)
    if row is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    delete_session_files(id)
    delete_session_workflow_data(id)
    conn = get_connection()
    try:
        conn.execute("DELETE FROM sessions WHERE id = ?", (id,))
        conn.commit()
    finally:
        conn.close()

    return {"deleted": True, "session_id": id}
