from __future__ import annotations

from pydantic import BaseModel, Field

from app.models.drift import DriftReport
from app.models.operation import Operation


class Recipe(BaseModel):
    """Reusable cleaning pipeline saved from a validated session (params only, no row data)."""

    id: str = Field(..., description="Unique identifier for this saved recipe.")
    name: str = Field(..., description="Human-readable recipe name.")
    created_at: str = Field(..., description="UTC ISO-8601 timestamp when the recipe was saved.")
    source_filename: str = Field(..., description="Filename of the original dataset used to build the recipe.")
    operations: list[Operation] = Field(
        ...,
        description="Ordered list of cleaning operations (parameters only, no row data).",
    )
    expected_columns: list[dict[str, str]] = Field(
        ...,
        description="Expected columns as dicts of {'name': ..., 'inferred_type': ...}.",
    )


class RecipeRunResult(BaseModel):
    """Result of running a saved recipe against a newly uploaded file."""

    recipe_id: str = Field(..., description="ID of the recipe that was executed.")
    new_session_id: str = Field(..., description="ID of the new session created for the uploaded file.")
    drift: DriftReport = Field(..., description="Schema and format drift report against the recipe.")
    needs_review: list[str] = Field(
        default_factory=list,
        description="Plain-English checklist of items a human must review or confirm before applying.",
    )
