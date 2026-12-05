from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class SessionStatus(str, Enum):
    """Lifecycle stages a dataset session moves through."""

    uploaded = "uploaded"
    profiled = "profiled"
    issues_detected = "issues_detected"
    cleaning = "cleaning"
    validated = "validated"
    exported = "exported"


class Severity(str, Enum):
    """How serious a detected data quality issue is."""

    low = "low"
    medium = "medium"
    high = "high"


class IssueType(str, Enum):
    """Categories of data quality problems Quantaura can detect."""

    missing_values = "missing_values"
    duplicate_rows = "duplicate_rows"
    mixed_date_formats = "mixed_date_formats"
    inconsistent_labels = "inconsistent_labels"
    invalid_values = "invalid_values"
    extra_whitespace = "extra_whitespace"
    type_mismatch = "type_mismatch"
    outliers = "outliers"


class OperationType(str, Enum):
    """Cleaning actions that can be proposed, approved, and applied to a dataset."""

    standardize_dates = "standardize_dates"
    normalize_labels = "normalize_labels"
    drop_duplicates = "drop_duplicates"
    trim_whitespace = "trim_whitespace"
    fill_missing = "fill_missing"
    convert_type = "convert_type"


class OperationStatus(str, Enum):
    """Approval and execution state of a cleaning operation."""

    proposed = "proposed"
    approved = "approved"
    rejected = "rejected"
    applied = "applied"


class DriftType(str, Enum):
    """Schema or format changes detected when re-running a recipe on a new file."""

    column_renamed = "column_renamed"
    column_missing = "column_missing"
    column_added = "column_added"
    type_changed = "type_changed"
    date_format_changed = "date_format_changed"


class ErrorResponse(BaseModel):
    """Standard JSON error shape returned for 4xx/5xx API errors."""

    code: str = Field(..., description="Short machine-readable error code, e.g. 'SESSION_NOT_FOUND'.")
    message: str = Field(..., description="Plain-English explanation of what went wrong.")
    details: dict[str, Any] | None = Field(
        default=None,
        description="Optional extra context about the error (such as the missing ID).",
    )
