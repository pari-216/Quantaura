from __future__ import annotations

import json
from collections.abc import Callable, Coroutine
from typing import Any, Literal

from fastapi import APIRouter, Body, File, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from app.config import PROJECT_ROOT
from app.models.ai import AIContext, AIExplanation
from app.models.audit import AuditEntry, AuditLog
from app.models.common import ErrorResponse, OperationStatus
from app.models.dataset import DataPreview, DatasetProfile, SessionInfo
from app.models.issue import Issue
from app.models.operation import ApplyResult, Operation, OperationPreview
from app.models.quality import QualityScore
from app.models.recipe import Recipe, RecipeRunResult
from app.services.audit_hash import GENESIS_HASH, compute_entry_hash, verify_chain

EXAMPLES_DIR = PROJECT_ROOT / "docs" / "examples"


def _load_example(filename: str) -> dict[str, Any]:
    """Load an example JSON payload from docs/examples/ so mocks and docs never drift."""
    path = EXAMPLES_DIR / filename
    return json.loads(path.read_text(encoding="utf-8"))


def _not_found(code: str, message: str, details: dict[str, Any]) -> JSONResponse:
    """Return a 404 JSONResponse matching the standard ErrorResponse model."""
    err = ErrorResponse(code=code, message=message, details=details)
    return JSONResponse(status_code=404, content=err.model_dump())


class MockAPIRoute(APIRoute):
    """Custom APIRoute that automatically attaches X-Quantaura-Mock: true to every response."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original_handler = super().get_route_handler()

        async def custom_handler(request: Request) -> Response:
            response = await original_handler(request)
            response.headers["X-Quantaura-Mock"] = "true"
            return response

        return custom_handler


router = APIRouter(route_class=MockAPIRoute, tags=["mock-contract"])

_NOT_FOUND_RESPONSE = {404: {"model": ErrorResponse, "description": "Resource not found"}}


def _mock_session_id() -> str:
    return str(_load_example("session_info.json")["id"])


def _mock_issue_id() -> str:
    return str(_load_example("issue.json")["id"])


def _mock_operation_id() -> str:
    return str(_load_example("operation.json")["id"])


def _mock_recipe_id() -> str:
    return str(_load_example("recipe.json")["id"])


@router.post(
    "/sessions",
    response_model=SessionInfo,
    description="MOCK: Upload a CSV/Excel dataset and create a new session.",
)
async def mock_upload_session(
    file: UploadFile | None = File(
        default=None,
        description="Optional CSV or Excel file (ignored in Phase 2 mock).",
    ),
) -> SessionInfo:
    return SessionInfo.model_validate(_load_example("session_info.json"))


@router.get(
    "/sessions/{id}",
    response_model=SessionInfo,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Fetch metadata for a single dataset session by ID.",
)
def mock_get_session(id: str) -> SessionInfo | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    return SessionInfo.model_validate(_load_example("session_info.json"))


@router.get(
    "/sessions/{id}/preview",
    response_model=DataPreview,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Return a tabular slice of rows for the dataset preview table.",
)
def mock_get_preview(
    id: str,
    limit: int = Query(default=20, ge=1, le=100, description="Maximum number of preview rows to return."),
) -> DataPreview | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    preview = DataPreview.model_validate(_load_example("data_preview.json"))
    preview.rows = preview.rows[:limit]
    return preview


@router.get(
    "/sessions/{id}/profile",
    response_model=DatasetProfile,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Return column types, missing counts, unique counts, and numeric stats.",
)
def mock_get_profile(id: str) -> DatasetProfile | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    return DatasetProfile.model_validate(_load_example("dataset_profile.json"))


@router.get(
    "/sessions/{id}/quality",
    response_model=QualityScore,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Return the quality score breakdown across all four quality dimensions.",
)
def mock_get_quality(id: str) -> QualityScore | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    return QualityScore.model_validate(_load_example("quality_score.json"))


@router.get(
    "/sessions/{id}/issues",
    response_model=list[Issue],
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: List detected data quality issues for a session.",
)
def mock_list_issues(id: str) -> list[Issue] | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    return [Issue.model_validate(_load_example("issue.json"))]


@router.get(
    "/sessions/{id}/issues/{issue_id}/explanation",
    response_model=AIExplanation,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Return a grounded plain-English explanation for a specific issue.",
)
def mock_get_issue_explanation(id: str, issue_id: str) -> AIExplanation | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    if issue_id != _mock_issue_id():
        return _not_found(
            "ISSUE_NOT_FOUND",
            f"No issue found with ID '{issue_id}' in session '{id}'.",
            {"session_id": id, "issue_id": issue_id},
        )
    return AIExplanation.model_validate(_load_example("ai_explanation.json"))


@router.get(
    "/sessions/{id}/operations",
    response_model=list[Operation],
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: List proposed, approved, rejected, or applied cleaning operations.",
)
def mock_list_operations(id: str) -> list[Operation] | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    return [Operation.model_validate(_load_example("operation.json"))]


@router.post(
    "/sessions/{id}/operations/{op_id}/preview",
    response_model=OperationPreview,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Preview before/after sample rows for a single cleaning operation.",
)
def mock_preview_operation(id: str, op_id: str) -> OperationPreview | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    if op_id != _mock_operation_id():
        return _not_found(
            "OPERATION_NOT_FOUND",
            f"No operation found with ID '{op_id}' in session '{id}'.",
            {"session_id": id, "operation_id": op_id},
        )
    return OperationPreview.model_validate(_load_example("operation_preview.json"))


@router.post(
    "/sessions/{id}/operations/{op_id}/approve",
    response_model=Operation,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Mark a proposed cleaning operation as approved.",
)
def mock_approve_operation(id: str, op_id: str) -> Operation | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    if op_id != _mock_operation_id():
        return _not_found(
            "OPERATION_NOT_FOUND",
            f"No operation found with ID '{op_id}' in session '{id}'.",
            {"session_id": id, "operation_id": op_id},
        )
    op = Operation.model_validate(_load_example("operation.json"))
    op.status = OperationStatus.approved
    return op


@router.post(
    "/sessions/{id}/operations/{op_id}/reject",
    response_model=Operation,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Mark a proposed cleaning operation as rejected.",
)
def mock_reject_operation(id: str, op_id: str) -> Operation | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    if op_id != _mock_operation_id():
        return _not_found(
            "OPERATION_NOT_FOUND",
            f"No operation found with ID '{op_id}' in session '{id}'.",
            {"session_id": id, "operation_id": op_id},
        )
    op = Operation.model_validate(_load_example("operation.json"))
    op.status = OperationStatus.rejected
    return op


@router.post(
    "/sessions/{id}/apply",
    response_model=ApplyResult,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Apply all approved operations and return before/after quality scores.",
)
def mock_apply_operations(id: str) -> ApplyResult | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    return ApplyResult.model_validate(_load_example("apply_result.json"))


@router.post(
    "/sessions/{id}/validate",
    response_model=QualityScore,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Re-run quality checks after cleaning and return the updated QualityScore.",
)
def mock_validate_session(id: str) -> QualityScore | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    apply_result = ApplyResult.model_validate(_load_example("apply_result.json"))
    return apply_result.quality_after


def _build_verified_audit_log(session_id: str) -> AuditLog:
    """Load audit entries from example JSON and compute a real SHA-256 hash chain."""
    raw_log = _load_example("audit_log.json")
    prev_hash = GENESIS_HASH
    built_entries: list[AuditEntry] = []

    for raw_entry in raw_log["entries"]:
        entry_data = {**raw_entry, "session_id": session_id, "prev_hash": prev_hash}
        entry_data["entry_hash"] = compute_entry_hash(prev_hash, entry_data)
        built_entries.append(AuditEntry.model_validate(entry_data))
        prev_hash = entry_data["entry_hash"]

    return AuditLog(
        session_id=session_id,
        entries=built_entries,
        chain_valid=verify_chain(built_entries),
    )


@router.get(
    "/sessions/{id}/audit",
    response_model=AuditLog,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Return the hash-chained audit trail built with the real audit_hash helper.",
)
def mock_get_audit(id: str) -> AuditLog | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    return _build_verified_audit_log(id)


@router.get(
    "/sessions/{id}/export",
    response_model=dict[str, Any],
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Export cleaned dataset, quality report, or audit log depending on `kind`.",
)
def mock_export_session(
    id: str,
    kind: Literal["cleaned", "report", "audit"] = Query(
        default="cleaned",
        description="Artifact to export: 'cleaned', 'report', or 'audit'.",
    ),
) -> dict[str, Any] | JSONResponse:
    if id != _mock_session_id():
        return _not_found("SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    if kind == "cleaned":
        return {
            "session_id": id,
            "kind": "cleaned",
            "filename": "bank_transactions_jan_2026_cleaned.csv",
            "content_type": "text/csv",
            "content": (
                "transaction_id,transaction_date,merchant,category,amount,city\n"
                "TXN-1001,2026-01-05,Blue Bottle Coffee,Coffee,5.75,Austin\n"
                "TXN-1002,2026-01-06,Whole Foods Market,Groceries,84.2,Austin\n"
            ),
        }
    if kind == "report":
        report = _load_example("apply_result.json")
        return {
            "session_id": id,
            "kind": "report",
            "filename": "quantaura_quality_report.json",
            "content_type": "application/json",
            "content": report,
        }
    audit_log = _build_verified_audit_log(id)
    return {
        "session_id": id,
        "kind": "audit",
        "filename": "quantaura_audit_log.json",
        "content_type": "application/json",
        "content": audit_log.model_dump(),
    }


@router.get(
    "/ai/context/{session_id}",
    response_model=AIContext,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Show the privacy-safe summary metadata shared with the AI assistant.",
)
def mock_get_ai_context(session_id: str) -> AIContext | JSONResponse:
    if session_id != _mock_session_id():
        return _not_found(
            "SESSION_NOT_FOUND",
            f"No session found with ID '{session_id}'.",
            {"session_id": session_id},
        )
    return AIContext.model_validate(_load_example("ai_context.json"))


@router.post(
    "/recipes",
    response_model=Recipe,
    description="MOCK: Save a reusable cleaning recipe from a validated session.",
)
def mock_create_recipe(
    payload: dict[str, Any] | None = Body(
        default=None,
        description="Optional request body containing `session_id` and `name`.",
    ),
) -> Recipe:
    return Recipe.model_validate(_load_example("recipe.json"))


@router.get(
    "/recipes",
    response_model=list[Recipe],
    description="MOCK: List all saved reusable cleaning recipes.",
)
def mock_list_recipes() -> list[Recipe]:
    return [Recipe.model_validate(_load_example("recipe.json"))]


@router.post(
    "/recipes/{id}/run",
    response_model=RecipeRunResult,
    responses=_NOT_FOUND_RESPONSE,
    description="MOCK: Upload a new dataset against a saved recipe and detect schema drift.",
)
async def mock_run_recipe(
    id: str,
    file: UploadFile | None = File(
        default=None,
        description="Optional next-month CSV or Excel file (ignored in Phase 2 mock).",
    ),
) -> RecipeRunResult | JSONResponse:
    if id != _mock_recipe_id():
        return _not_found("RECIPE_NOT_FOUND", f"No recipe found with ID '{id}'.", {"recipe_id": id})
    return RecipeRunResult.model_validate(_load_example("recipe_run_result.json"))
