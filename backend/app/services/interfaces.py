from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

import pandas as pd

from app.models.ai import AIContext, AIExplanation
from app.models.dataset import DatasetProfile
from app.models.drift import DriftReport
from app.models.issue import Issue
from app.models.operation import Operation, OperationPreview
from app.models.quality import QualityScore
from app.models.recipe import Recipe


@runtime_checkable
class ProfilingEngine(Protocol):
    """
    Interface for Member 2's profiling, issue detection, quality scoring, and drift engine.

    Rules:
    - Read-only: NEVER modify the input DataFrame `df` in place.
    - Input `df` always comes from `load_original_dataframe`, so all values are strings
      (or missing NaN/None). Convert numbers/dates inside your own functions on copies.
    """

    def profile_dataset(self, df: pd.DataFrame, session_id: str) -> DatasetProfile:
        """Inspect columns, missing counts, unique values, and numeric stats for `df`."""
        ...

    def detect_issues(self, df: pd.DataFrame, session_id: str) -> list[Issue]:
        """Scan `df` and return concrete data quality issues with stable IDs and up to 5 examples each."""
        ...

    def compute_quality(
        self,
        df: pd.DataFrame,
        issues: list[Issue],
        session_id: str,
    ) -> QualityScore:
        """Score completeness, validity, uniqueness, and consistency; use score=None if unassessed."""
        ...

    def detect_drift(self, df: pd.DataFrame, recipe: Recipe) -> DriftReport:
        """Compare a newly uploaded DataFrame against a saved Recipe's expected columns/formats."""
        ...


@runtime_checkable
class CleaningEngine(Protocol):
    """
    Interface for Member 3's deterministic data cleaning engine.

    Rules:
    - NEVER modify the input DataFrame `df` in place; always work on and return a copy.
    - No AI code execution; all transformations must be deterministic and parameter-driven.
    - Input `df` contains original all-text values; parse/format safely inside your methods.
    """

    def propose_operations(self, df: pd.DataFrame, issues: list[Issue]) -> list[Operation]:
        """Turn detected issues into an ordered list of proposed cleaning operations."""
        ...

    def preview_operation(self, df: pd.DataFrame, operation: Operation) -> OperationPreview:
        """Simulate a single operation on a copy of `df` and return up to 20 before/after rows."""
        ...

    def apply_operations(self, df: pd.DataFrame, operations: list[Operation]) -> pd.DataFrame:
        """Apply `operations` in the exact given order to a copy of `df` and return the cleaned copy."""
        ...


@runtime_checkable
class AIEngine(Protocol):
    """
    Interface for Member 4's grounded AI explanation engine.

    Rules:
    - Must work even when AI is disabled or offline by returning deterministic fallback text
      with `ai_generated=False`.
    - NEVER pass raw dataset rows to an AI provider; only aggregated summary facts are allowed.
    - Every number or statistic in `AIExplanation` must come from `facts` supplied by the engine.
    """

    def explain_issue(self, issue: Issue, facts: dict[str, Any]) -> AIExplanation:
        """Generate a grounded plain-English explanation and recommendation for one issue."""
        ...

    def build_context(self, session_id: str, issue: Issue) -> AIContext:
        """Build the privacy-safe AIContext record (`contains_raw_rows=False`) for transparency."""
        ...
