from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.models.common import IssueType, OperationType, Severity


class Issue(BaseModel):
    """A concrete data quality problem found during profiling/validation."""

    id: str = Field(..., description="Stable identifier for this issue within the session.")
    type: IssueType = Field(..., description="Category of data quality issue detected.")
    column: str | None = Field(
        default=None,
        description="Column affected by the issue, or null for row-level issues such as duplicate rows.",
    )
    severity: Severity = Field(..., description="Estimated impact severity: low, medium, or high.")
    affected_count: int = Field(..., ge=0, description="Number of rows or cells affected by this issue.")
    examples: list[dict[str, Any]] = Field(
        default_factory=list,
        max_length=5,
        description="Up to 5 sample dicts, each containing 'row_index' and 'value'.",
    )
    suggested_operation: OperationType | None = Field(
        default=None,
        description="Recommended cleaning operation type, or null if manual review is needed.",
    )
    rationale: str = Field(
        ...,
        description="Plain-English explanation of why this was flagged as an issue.",
    )
