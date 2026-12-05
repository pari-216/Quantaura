from __future__ import annotations

from pydantic import BaseModel, Field

from app.models.common import DriftType


class DriftItem(BaseModel):
    """One schema or format difference detected between a recipe and a new dataset."""

    type: DriftType = Field(..., description="Category of drift detected.")
    column: str = Field(..., description="Name of the affected column.")
    expected: str | None = Field(
        default=None,
        description="What the saved recipe expected (column name, type, or format), if applicable.",
    )
    found: str | None = Field(
        default=None,
        description="What was actually found in the new file, if applicable.",
    )
    message: str = Field(..., description="Plain-English description of the drift for a human reviewer.")


class DriftReport(BaseModel):
    """Summary of all schema/format drift items found when re-running a recipe."""

    has_drift: bool = Field(..., description="True if at least one drift item was detected.")
    items: list[DriftItem] = Field(
        default_factory=list,
        description="List of detected drift items.",
    )
