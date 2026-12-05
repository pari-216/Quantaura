from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from typing import Any

from app.db import get_connection
from app.models.audit import AuditEntry, AuditLog
from app.services.audit_hash import GENESIS_HASH, compute_entry_hash, verify_chain


def append_entry(
    session_id: str,
    actor: str,
    action: str,
    details: dict[str, Any],
    rationale: str,
) -> AuditEntry:
    """
    Append a tamper-evident audit entry for `session_id` inside a write transaction.

    Uses `BEGIN IMMEDIATE` so two concurrent requests cannot read the same `seq`
    or `prev_hash` and fork the hash chain.
    """
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        last_row = conn.execute(
            """
            SELECT seq, entry_hash
            FROM audit_entries
            WHERE session_id = ?
            ORDER BY seq DESC
            LIMIT 1
            """,
            (session_id,),
        ).fetchone()

        if last_row is None:
            seq = 1
            prev_hash = GENESIS_HASH
        else:
            seq = int(last_row["seq"]) + 1
            prev_hash = str(last_row["entry_hash"])

        entry_id = f"aud_{secrets.token_hex(6)}"
        timestamp = datetime.now(timezone.utc).isoformat()

        entry_payload = {
            "id": entry_id,
            "session_id": session_id,
            "timestamp": timestamp,
            "actor": actor,
            "action": action,
            "details": details,
            "rationale": rationale,
            "prev_hash": prev_hash,
        }
        entry_hash = compute_entry_hash(prev_hash, entry_payload)

        conn.execute(
            """
            INSERT INTO audit_entries (
                id, session_id, seq, timestamp, actor, action,
                details, rationale, prev_hash, entry_hash
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry_id,
                session_id,
                seq,
                timestamp,
                actor,
                action,
                json.dumps(details, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
                rationale,
                prev_hash,
                entry_hash,
            ),
        )
        conn.commit()
        return AuditEntry(**entry_payload, entry_hash=entry_hash)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_audit_log(session_id: str) -> AuditLog:
    """
    Load all stored audit entries for `session_id` and verify the SHA-256 chain.

    `chain_valid` is True only if every entry matches its computed hash and `prev_hash`
    links cleanly back to "GENESIS".
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, session_id, timestamp, actor, action, details, rationale, prev_hash, entry_hash
            FROM audit_entries
            WHERE session_id = ?
            ORDER BY seq ASC
            """,
            (session_id,),
        ).fetchall()
    finally:
        conn.close()

    entries: list[AuditEntry] = []
    for row in rows:
        try:
            details_dict = json.loads(row["details"]) if row["details"] else {}
        except json.JSONDecodeError:
            # If someone tampered with the raw JSON in SQLite, keep the raw string wrapped
            # so verify_chain detects the mismatch instead of crashing.
            details_dict = {"_corrupted_raw": row["details"]}

        entries.append(
            AuditEntry(
                id=row["id"],
                session_id=row["session_id"],
                timestamp=row["timestamp"],
                actor=row["actor"],
                action=row["action"],
                details=details_dict,
                rationale=row["rationale"],
                prev_hash=row["prev_hash"],
                entry_hash=row["entry_hash"],
            )
        )

    return AuditLog(
        session_id=session_id,
        entries=entries,
        chain_valid=verify_chain(entries),
    )
