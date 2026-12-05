from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

QualityDimensionName = Literal["completeness", "validity", "uniqueness", "consistency"]


class QualityDimension(BaseModel):
    """Score and explanation for a single data quality dimension."""

    name: QualityDimensionName = Field(
        ...,
        description="Quality dimension name: completeness, validity, uniqueness, or consistency.",
    )
    score: float | None = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Score from 0 to 100, or null if this dimension was not assessed.",
    )
    assessed: bool = Field(
        ...,
        description="True if enough rules/checks ran to score this dimension; false otherwise.",
    )
    weight: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Weight of this dimension when computing the composite quality score.",
    )
    explanation: str = Field(
        ...,
        description="Plain-English explanation of how this score was calculated or why it was not assessed.",
    )

    @model_validator(mode="after")
    def score_must_be_null_when_not_assessed(self) -> QualityDimension:
        """Never return a fake score (like 100) for an unassessed dimension."""
        if not self.assessed and self.score is not None:
            raise ValueError("score must be null when assessed is false")
        return self


class QualityScore(BaseModel):
    """Overall data quality assessment across all four dimensions."""

    session_id: str = Field(..., description="ID of the session being scored.")
    dimensions: list[QualityDimension] = Field(
        ...,
        description="List of individual quality dimension results.",
    )
    composite: float | None = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Weighted composite score (0-100), or null if no dimension was assessed.",
    )
    formula_description: str = Field(
        ...,
        description="Plain-English description of how the composite score combines the assessed dimensions.",
    )

    @model_validator(mode="after")
    def composite_null_if_nothing_assessed(self) -> QualityScore:
        """If no dimensions were assessed, composite must be null."""
        if not any(dim.assessed for dim in self.dimensions) and self.composite is not None:
            raise ValueError("composite must be null when no dimensions are assessed")
        return self
