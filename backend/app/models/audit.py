from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class AuditEntry(BaseModel):
    """A single tamper-evident event in a session's audit trail."""

    id: str = Field(..., description="Unique identifier for this audit entry.")
    session_id: str = Field(..., description="ID of the session this event belongs to.")
    timestamp: str = Field(..., description="UTC ISO-8601 timestamp when the event occurred.")
    actor: str = Field(..., description="Who triggered the action (e.g. 'user', 'system', 'ai').")
    action: str = Field(..., description="Short name of the action (e.g. 'operation_approved').")
    details: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured metadata describing the action.",
    )
    rationale: str = Field(..., description="Plain-English reason recorded for this action.")
    prev_hash: str = Field(
        ...,
        description="SHA-256 hex digest of the previous entry, or 'GENESIS' for the first entry.",
    )
    entry_hash: str = Field(
        ...,
        description="SHA-256 hex digest of prev_hash + canonical JSON of this entry's fields.",
    )


class AuditLog(BaseModel):
    """Complete hash-chained audit trail for a session."""

    session_id: str = Field(..., description="ID of the session this audit log belongs to.")
    entries: list[AuditEntry] = Field(..., description="Chronological list of audit entries.")
    chain_valid: bool = Field(
        ...,
        description="True only if every entry's hash and prev_hash link verifies intact.",
    )
