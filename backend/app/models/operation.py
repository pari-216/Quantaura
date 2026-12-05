from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.models.common import OperationStatus, OperationType
from app.models.quality import QualityScore


class Operation(BaseModel):
    """A proposed, approved, rejected, or applied data cleaning step."""

    id: str = Field(..., description="Unique identifier for this operation.")
    type: OperationType = Field(..., description="Kind of cleaning transformation to perform.")
    columns: list[str] = Field(..., description="Column names targeted by this operation.")
    params: dict[str, Any] = Field(
        default_factory=dict,
        description="Parameters configuring how the operation runs (no raw row data).",
    )
    rationale: str = Field(..., description="Plain-English reason why this operation is recommended.")
    status: OperationStatus = Field(..., description="Current approval/execution status.")
    affected_count: int = Field(..., ge=0, description="Estimated or actual number of rows affected.")
    created_at: str = Field(..., description="UTC ISO-8601 timestamp when the operation was created.")


class OperationPreview(BaseModel):
    """Side-by-side sample of rows before and after applying a single operation."""

    operation_id: str = Field(..., description="ID of the operation being previewed.")
    before: list[dict[str, Any]] = Field(
        default_factory=list,
        max_length=20,
        description="Up to 20 sample row dicts before the operation is applied.",
    )
    after: list[dict[str, Any]] = Field(
        default_factory=list,
        max_length=20,
        description="Up to 20 sample row dicts after the operation is applied.",
    )
    affected_count: int = Field(..., ge=0, description="Total number of rows this operation will change.")


class ApplyResult(BaseModel):
    """Summary returned after applying all approved operations to a session."""

    session_id: str = Field(..., description="ID of the cleaned session.")
    applied_operation_ids: list[str] = Field(
        ...,
        description="Ordered list of operation IDs that were applied.",
    )
    rows_before: int = Field(..., ge=0, description="Row count before applying operations.")
    rows_after: int = Field(..., ge=0, description="Row count after applying operations.")
    quality_before: QualityScore = Field(..., description="Quality score measured before cleaning.")
    quality_after: QualityScore = Field(..., description="Quality score measured after cleaning.")
