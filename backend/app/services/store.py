from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from app.db import get_connection
from app.models.common import OperationStatus, SessionStatus
from app.models.dataset import DatasetProfile
from app.models.issue import Issue
from app.models.operation import Operation
from app.models.quality import QualityScore


def update_session_status(session_id: str, status: SessionStatus) -> None:
    """Persist the updated workflow status for a session."""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE sessions SET status = ? WHERE id = ?",
            (status.value, session_id),
        )
        conn.commit()
    finally:
        conn.close()


def save_profile(session_id: str, profile: DatasetProfile) -> None:
    """Cache the computed DatasetProfile JSON on the session row."""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE sessions SET profile_json = ? WHERE id = ?",
            (profile.model_dump_json(), session_id),
        )
        conn.commit()
    finally:
        conn.close()


def load_profile(session_id: str) -> DatasetProfile | None:
    """Return the cached DatasetProfile for a session, or None if not profiled yet."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT profile_json FROM sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if row is None or not row["profile_json"]:
            return None
        return DatasetProfile.model_validate_json(row["profile_json"])
    finally:
        conn.close()


def save_issues(session_id: str, issues: list[Issue]) -> None:
    """Save detected issues for a session without creating duplicates."""
    conn = get_connection()
    try:
        conn.execute("DELETE FROM issues WHERE session_id = ?", (session_id,))
        for issue in issues:
            conn.execute(
                """
                INSERT INTO issues (session_id, issue_id, json)
                VALUES (?, ?, ?)
                """,
                (session_id, issue.id, issue.model_dump_json()),
            )
        conn.commit()
    finally:
        conn.close()


def load_issues(session_id: str) -> list[Issue]:
    """Load all stored issues for a session."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT json FROM issues WHERE session_id = ? ORDER BY rowid ASC",
            (session_id,),
        ).fetchall()
        return [Issue.model_validate_json(row["json"]) for row in rows]
    finally:
        conn.close()


def save_operations(session_id: str, operations: list[Operation]) -> list[Operation]:
    """
    Store proposed operations in order without duplicating or overwriting existing ones.

    If operations are already stored for `session_id`, any existing operation keeps its
    current approval/execution status (`approved`, `rejected`, `applied`), and only
    genuinely new `operation_id`s are inserted.
    """
    conn = get_connection()
    try:
        existing_rows = conn.execute(
            "SELECT operation_id, position FROM operations WHERE session_id = ?",
            (session_id,),
        ).fetchall()
        existing_ids = {row["operation_id"] for row in existing_rows}
        next_pos = max((row["position"] for row in existing_rows), default=-1) + 1

        inserted: list[Operation] = []
        for op in operations:
            if op.id in existing_ids:
                continue
            conn.execute(
                """
                INSERT INTO operations (session_id, operation_id, position, status, json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, op.id, next_pos, op.status.value, op.model_dump_json()),
            )
            next_pos += 1
            existing_ids.add(op.id)
            inserted.append(op)

        conn.commit()
        return inserted
    finally:
        conn.close()


def load_operations(session_id: str) -> list[Operation]:
    """Return all stored operations for a session ordered by `position`."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT json FROM operations WHERE session_id = ? ORDER BY position ASC",
            (session_id,),
        ).fetchall()
        return [Operation.model_validate_json(row["json"]) for row in rows]
    finally:
        conn.close()


def load_operation(session_id: str, operation_id: str) -> Operation | None:
    """Return one stored operation by ID, or None if not found."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT json FROM operations WHERE session_id = ? AND operation_id = ?",
            (session_id, operation_id),
        ).fetchone()
        if row is None:
            return None
        return Operation.model_validate_json(row["json"])
    finally:
        conn.close()


def update_operation_status(
    session_id: str,
    operation_id: str,
    status: OperationStatus,
) -> Operation | None:
    """Update the status column and JSON payload for one stored operation."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT json FROM operations WHERE session_id = ? AND operation_id = ?",
            (session_id, operation_id),
        ).fetchone()
        if row is None:
            return None

        op = Operation.model_validate_json(row["json"])
        op.status = status
        conn.execute(
            "UPDATE operations SET status = ?, json = ? WHERE session_id = ? AND operation_id = ?",
            (status.value, op.model_dump_json(), session_id, operation_id),
        )
        conn.commit()
        return op
    finally:
        conn.close()


def save_quality_snapshot(
    session_id: str,
    kind: Literal["before", "after"],
    score: QualityScore,
    *,
    overwrite: bool = False,
) -> QualityScore:
    """
    Save a 'before' or 'after' QualityScore snapshot.

    When `overwrite=False` (used for the initial 'before' snapshot), an existing
    snapshot is preserved so the baseline score before cleaning never drifts.
    """
    conn = get_connection()
    try:
        existing = conn.execute(
            "SELECT json FROM quality_snapshots WHERE session_id = ? AND kind = ?",
            (session_id, kind),
        ).fetchone()
        if existing is not None and not overwrite:
            return QualityScore.model_validate_json(existing["json"])

        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO quality_snapshots (session_id, kind, json, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(session_id, kind) DO UPDATE SET
                json = excluded.json,
                created_at = excluded.created_at
            """,
            (session_id, kind, score.model_dump_json(), now_iso),
        )
        conn.commit()
        return score
    finally:
        conn.close()


def load_quality_snapshot(
    session_id: str,
    kind: Literal["before", "after"],
) -> QualityScore | None:
    """Load the 'before' or 'after' QualityScore snapshot, or None if not saved yet."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT json FROM quality_snapshots WHERE session_id = ? AND kind = ?",
            (session_id, kind),
        ).fetchone()
        if row is None:
            return None
        return QualityScore.model_validate_json(row["json"])
    finally:
        conn.close()


def delete_session_workflow_data(session_id: str) -> None:
    """Clean up all workflow rows (issues, operations, quality snapshots, audit) for a session."""
    conn = get_connection()
    try:
        conn.execute("DELETE FROM issues WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM operations WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM quality_snapshots WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM audit_entries WHERE session_id = ?", (session_id,))
        conn.commit()
    finally:
        conn.close()
