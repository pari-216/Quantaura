from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.models.common import SessionStatus


class SessionInfo(BaseModel):
    """Summary metadata for a single uploaded dataset session."""

    id: str = Field(..., description="Unique identifier for this upload session.")
    filename: str = Field(..., description="Original CSV or Excel filename uploaded by the user.")
    status: SessionStatus = Field(..., description="Current stage of this session in the workflow.")
    row_count: int = Field(..., ge=0, description="Total number of data rows in the dataset.")
    column_count: int = Field(..., ge=0, description="Total number of columns in the dataset.")
    created_at: str = Field(..., description="UTC ISO-8601 timestamp when the session was created.")
    warnings: list[str] = Field(
        default_factory=list,
        description="Non-fatal upload warnings (such as renamed headers or multiple Excel sheets).",
    )
    sheet_names: list[str] = Field(
        default_factory=list,
        description="Sheet names found in an Excel workbook (empty for CSV files).",
    )
    encoding: str | None = Field(
        default=None,
        description="Detected text encoding for CSV files (e.g. 'utf-8', 'utf-8-sig', 'latin-1').",
    )
    delimiter: str | None = Field(
        default=None,
        description="Detected field delimiter for CSV files (e.g. ',', ';', '\\t', '|').",
    )
    file_size_bytes: int | None = Field(
        default=None,
        ge=0,
        description="Size of the uploaded original file in bytes.",
    )


class ColumnProfile(BaseModel):
    """Statistical and type summary for one column in the dataset."""

    name: str = Field(..., description="Column header name.")
    inferred_type: str = Field(
        ...,
        description="Detected data type for the column (e.g. 'string', 'float', 'integer', 'date_string').",
    )
    missing_count: int = Field(..., ge=0, description="Number of null or empty values in this column.")
    missing_pct: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="Percentage of rows missing a value in this column (0 to 100).",
    )
    unique_count: int = Field(..., ge=0, description="Number of distinct non-null values.")
    sample_values: list[Any] = Field(
        default_factory=list,
        max_length=5,
        description="Up to 5 representative sample values from this column.",
    )
    min: float | None = Field(default=None, description="Minimum numeric value, if the column is numeric.")
    max: float | None = Field(default=None, description="Maximum numeric value, if the column is numeric.")
    mean: float | None = Field(default=None, description="Arithmetic mean, if the column is numeric.")
    median: float | None = Field(default=None, description="Median value, if the column is numeric.")


class DatasetProfile(BaseModel):
    """Full profiling result for all columns and row-level duplicates in a session."""

    session_id: str = Field(..., description="ID of the session this profile belongs to.")
    row_count: int = Field(..., ge=0, description="Total number of rows profiled.")
    column_count: int = Field(..., ge=0, description="Total number of columns profiled.")
    duplicate_row_count: int = Field(..., ge=0, description="Number of exact duplicate rows detected.")
    columns: list[ColumnProfile] = Field(..., description="Per-column profile summaries.")


class DataPreview(BaseModel):
    """Tabular slice of dataset rows used to preview data in the UI."""

    columns: list[str] = Field(..., description="Ordered list of column names.")
    rows: list[list[Any]] = Field(..., description="Rows of values matching the order of `columns`.")
    total_rows: int = Field(..., ge=0, description="Total number of rows in the full dataset.")
