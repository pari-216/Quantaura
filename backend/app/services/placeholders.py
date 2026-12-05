from __future__ import annotations

import json
from typing import Any

import pandas as pd

from app.config import PROJECT_ROOT
from app.models.ai import AIContext, AIExplanation
from app.models.common import OperationStatus, OperationType
from app.models.dataset import ColumnProfile, DatasetProfile
from app.models.drift import DriftReport
from app.models.issue import Issue
from app.models.operation import Operation, OperationPreview
from app.models.quality import QualityScore
from app.models.recipe import Recipe

_EXAMPLES_DIR = PROJECT_ROOT / "docs" / "examples"


def _load_example(filename: str) -> dict[str, Any]:
    """Load a Phase 2 example JSON file so placeholder outputs match the contract."""
    return json.loads((_EXAMPLES_DIR / filename).read_text(encoding="utf-8"))


class PlaceholderProfilingEngine:
    """Stand-in profiling engine used until Member 2 plugs in RealProfilingEngine."""

    PLACEHOLDER = True

    def profile_dataset(self, df: pd.DataFrame, session_id: str) -> DatasetProfile:
        """Compute basic row/column/missing counts from `df` without real type inference."""
        row_count = len(df)
        columns: list[ColumnProfile] = []

        for col_name in df.columns:
            series = df[col_name]
            missing_count = int(series.isna().sum())
            missing_pct = round((missing_count / row_count) * 100.0, 2) if row_count else 0.0
            non_null = series.dropna()
            columns.append(
                ColumnProfile(
                    name=str(col_name),
                    inferred_type="string",
                    missing_count=missing_count,
                    missing_pct=missing_pct,
                    unique_count=int(non_null.nunique()),
                    sample_values=[str(v) for v in non_null.head(5).tolist()],
                )
            )

        return DatasetProfile(
            session_id=session_id,
            row_count=row_count,
            column_count=len(df.columns),
            duplicate_row_count=0,
            columns=columns,
        )

    def detect_issues(self, df: pd.DataFrame, session_id: str) -> list[Issue]:
        """Return the example Issue from docs/examples/issue.json as a placeholder."""
        return [Issue.model_validate(_load_example("issue.json"))]

    def compute_quality(
        self,
        df: pd.DataFrame,
        issues: list[Issue],
        session_id: str,
    ) -> QualityScore:
        """Return the example QualityScore with the real session_id filled in."""
        data = _load_example("quality_score.json")
        data["session_id"] = session_id
        for dim in data.get("dimensions", []):
            if dim.get("name") == "completeness" and len(df) > 0 and len(df.columns) > 0:
                total_cells = len(df) * len(df.columns)
                missing_cells = int(df.isna().sum().sum())
                dim["explanation"] = (
                    f"{missing_cells} missing cells out of {total_cells} total cells "
                    f"(placeholder quality score)."
                )
        return QualityScore.model_validate(data)

    def detect_drift(self, df: pd.DataFrame, recipe: Recipe) -> DriftReport:
        """Return the example DriftReport from docs/examples/drift_report.json."""
        return DriftReport.model_validate(_load_example("drift_report.json"))


class PlaceholderCleaningEngine:
    """Stand-in cleaning engine used until Member 3 plugs in RealCleaningEngine."""

    PLACEHOLDER = True

    def propose_operations(self, df: pd.DataFrame, issues: list[Issue]) -> list[Operation]:
        """Return example proposed operations (does not inspect real cell values)."""
        primary_op = Operation.model_validate(_load_example("operation.json"))
        primary_op.status = OperationStatus.proposed

        # Include a second proposed operation so callers/tests can approve one and reject or skip another.
        secondary_op = Operation(
            id="op_trim_ws_02",
            type=OperationType.trim_whitespace,
            columns=[str(c) for c in df.columns[:2]] if len(df.columns) >= 2 else [str(c) for c in df.columns],
            params={"strip_leading": True, "strip_trailing": True},
            rationale="Placeholder operation: trim leading and trailing whitespace from text columns.",
            status=OperationStatus.proposed,
            affected_count=0,
            created_at=primary_op.created_at,
        )
        return [primary_op, secondary_op]

    def preview_operation(self, df: pd.DataFrame, operation: Operation) -> OperationPreview:
        """Return the example OperationPreview with the requested operation_id."""
        data = _load_example("operation_preview.json")
        data["operation_id"] = operation.id
        return OperationPreview.model_validate(data)

    def apply_operations(self, df: pd.DataFrame, operations: list[Operation]) -> pd.DataFrame:
        """Placeholder cleaning does not alter data; returns an unchanged deep copy of `df`."""
        return df.copy(deep=True)


class PlaceholderAIEngine:
    """Stand-in AI engine used until Member 4 plugs in RealAIEngine."""

    PLACEHOLDER = True

    def explain_issue(self, issue: Issue, facts: dict[str, Any]) -> AIExplanation:
        """Return deterministic fallback explanation text from docs/examples/ai_explanation.json."""
        data = _load_example("ai_explanation.json")
        data["issue_id"] = issue.id
        data["ai_generated"] = False
        return AIExplanation.model_validate(data)

    def build_context(self, session_id: str, issue: Issue) -> AIContext:
        """Return the privacy-safe example AIContext with the real session_id."""
        data = _load_example("ai_context.json")
        data["session_id"] = session_id
        data["contains_raw_rows"] = False
        return AIContext.model_validate(data)
