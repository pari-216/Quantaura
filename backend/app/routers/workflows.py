from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, Header, Response
from fastapi.responses import JSONResponse

from app.config import settings
from app.db import get_connection
from app.models.audit import AuditLog
from app.models.common import ErrorResponse, OperationStatus, SessionStatus
from app.models.dataset import DatasetProfile
from app.models.issue import Issue
from app.models.operation import ApplyResult, Operation, OperationPreview
from app.models.quality import QualityScore
from app.services.audit_store import append_entry, get_audit_log
from app.services.engine_registry import (
    get_cleaning,
    get_engine_status,
    get_profiling,
    is_placeholder,
)
from app.services.file_loader import FileLoadError, load_original_dataframe
from app.services.store import (
    load_issues,
    load_operation,
    load_operations,
    load_profile,
    load_quality_snapshot,
    save_issues,
    save_operations,
    save_profile,
    save_quality_snapshot,
    update_operation_status,
    update_session_status,
)

router = APIRouter(tags=["workflow"])

_WORKFLOW_ERRORS = {
    404: {"model": ErrorResponse, "description": "Session or operation not found"},
    409: {"model": ErrorResponse, "description": "Workflow step called out of order"},
}


def _error_response(
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    """Build a JSONResponse matching the shared ErrorResponse contract."""
    payload = ErrorResponse(code=code, message=message, details=details)
    return JSONResponse(status_code=status_code, content=payload.model_dump())


def _resolve_actor(x_actor: str | None) -> str:
    """Use X-Actor header if provided, otherwise default to 'user'."""
    if x_actor and x_actor.strip():
        return x_actor.strip()
    return "user"


def _get_session_status(session_id: str) -> SessionStatus | None:
    """Return the SessionStatus for `session_id`, or None if the session does not exist."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT status FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            return None
        return SessionStatus(row["status"])
    finally:
        conn.close()


def _mark_placeholder_if_needed(response: Response, *engines: Any) -> None:
    """Attach X-Quantaura-Placeholder: true if any engine used for this response is a placeholder."""
    if any(is_placeholder(engine) for engine in engines):
        response.headers["X-Quantaura-Placeholder"] = "true"


@router.get(
    "/engine-status",
    response_model=dict[str, str],
    description="Report whether each pluggable engine ('profiling', 'cleaning', 'ai') is 'real' or 'placeholder'.",
)
def engine_status() -> dict[str, str]:
    return get_engine_status()


@router.get(
    "/sessions/{id}/profile",
    response_model=DatasetProfile,
    responses=_WORKFLOW_ERRORS,
    description="Profile the uploaded dataset, cache the result, and set status to 'profiled'.",
)
def profile_session(
    id: str,
    response: Response,
    x_actor: str | None = Header(default=None, alias="X-Actor"),
) -> DatasetProfile | JSONResponse:
    status = _get_session_status(id)
    if status is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    engine = get_profiling()
    _mark_placeholder_if_needed(response, engine)

    cached = load_profile(id)
    if cached is not None:
        return cached

    try:
        df = load_original_dataframe(id)
    except FileLoadError as exc:
        return _error_response(exc.status_code, exc.code, exc.message, exc.details)

    profile = engine.profile_dataset(df, id)
    save_profile(id, profile)
    if status == SessionStatus.uploaded:
        update_session_status(id, SessionStatus.profiled)

    append_entry(
        session_id=id,
        actor=_resolve_actor(x_actor),
        action="profile",
        details={"row_count": profile.row_count, "column_count": profile.column_count},
        rationale="Profiled original dataset columns, missing counts, and unique values.",
    )
    return profile


@router.get(
    "/sessions/{id}/issues",
    response_model=list[Issue],
    responses=_WORKFLOW_ERRORS,
    description="Detect data quality issues, store them, and propose cleaning operations.",
)
def detect_session_issues(
    id: str,
    response: Response,
    x_actor: str | None = Header(default=None, alias="X-Actor"),
) -> list[Issue] | JSONResponse:
    status = _get_session_status(id)
    if status is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    if status == SessionStatus.uploaded and load_profile(id) is None:
        return _error_response(
            409,
            "WORKFLOW_ORDER_ERROR",
            "Run dataset profiling (GET /api/sessions/{id}/profile) before detecting issues.",
            {"session_id": id, "current_status": status.value},
        )

    profiling_engine = get_profiling()
    cleaning_engine = get_cleaning()
    _mark_placeholder_if_needed(response, profiling_engine, cleaning_engine)

    existing_issues = load_issues(id)
    if existing_issues and status != SessionStatus.profiled:
        return existing_issues

    try:
        df = load_original_dataframe(id)
    except FileLoadError as exc:
        return _error_response(exc.status_code, exc.code, exc.message, exc.details)

    issues = profiling_engine.detect_issues(df, id)
    save_issues(id, issues)
    if status in (SessionStatus.uploaded, SessionStatus.profiled):
        update_session_status(id, SessionStatus.issues_detected)

    actor = _resolve_actor(x_actor)
    if not existing_issues:
        append_entry(
            session_id=id,
            actor=actor,
            action="issues_detected",
            details={"issue_count": len(issues), "issue_ids": [item.id for item in issues]},
            rationale=f"Detected {len(issues)} data quality issue(s) on the original dataset.",
        )

    # Propose operations only if none have been stored yet so repeated calls never
    # duplicate operations or reset user approvals/rejections.
    if not load_operations(id):
        proposed_ops = cleaning_engine.propose_operations(df, issues)
        inserted_ops = save_operations(id, proposed_ops)
        for op in inserted_ops:
            append_entry(
                session_id=id,
                actor=actor,
                action="operation_proposed",
                details={"operation_id": op.id, "type": op.type.value, "columns": op.columns},
                rationale=op.rationale,
            )

    return issues


@router.get(
    "/sessions/{id}/quality",
    response_model=QualityScore,
    responses=_WORKFLOW_ERRORS,
    description="Compute the dataset's quality score and store the initial 'before' snapshot.",
)
def get_session_quality(
    id: str,
    response: Response,
) -> QualityScore | JSONResponse:
    status = _get_session_status(id)
    if status is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    if status in (SessionStatus.uploaded, SessionStatus.profiled):
        return _error_response(
            409,
            "WORKFLOW_ORDER_ERROR",
            "Run issue detection (GET /api/sessions/{id}/issues) before computing quality score.",
            {"session_id": id, "current_status": status.value},
        )

    profiling_engine = get_profiling()
    _mark_placeholder_if_needed(response, profiling_engine)

    existing_before = load_quality_snapshot(id, "before")
    if existing_before is not None:
        return existing_before

    try:
        df = load_original_dataframe(id)
    except FileLoadError as exc:
        return _error_response(exc.status_code, exc.code, exc.message, exc.details)

    issues = load_issues(id)
    score = profiling_engine.compute_quality(df, issues, id)
    return save_quality_snapshot(id, "before", score, overwrite=False)


@router.get(
    "/sessions/{id}/operations",
    response_model=list[Operation],
    responses=_WORKFLOW_ERRORS,
    description="List stored cleaning operations in execution order.",
)
def list_session_operations(id: str) -> list[Operation] | JSONResponse:
    status = _get_session_status(id)
    if status is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    if status in (SessionStatus.uploaded, SessionStatus.profiled):
        return _error_response(
            409,
            "WORKFLOW_ORDER_ERROR",
            "Run issue detection before listing operations.",
            {"session_id": id, "current_status": status.value},
        )

    return load_operations(id)


@router.post(
    "/sessions/{id}/operations/{op_id}/preview",
    response_model=OperationPreview,
    responses=_WORKFLOW_ERRORS,
    description="Preview before/after sample rows (max 20) for a single cleaning operation.",
)
def preview_session_operation(
    id: str,
    op_id: str,
    response: Response,
    x_actor: str | None = Header(default=None, alias="X-Actor"),
) -> OperationPreview | JSONResponse:
    status = _get_session_status(id)
    if status is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    if status in (SessionStatus.uploaded, SessionStatus.profiled):
        return _error_response(
            409,
            "WORKFLOW_ORDER_ERROR",
            "Run issue detection before previewing operations.",
            {"session_id": id, "current_status": status.value},
        )

    op = load_operation(id, op_id)
    if op is None:
        return _error_response(
            404,
            "OPERATION_NOT_FOUND",
            f"No operation found with ID '{op_id}' in session '{id}'.",
            {"session_id": id, "operation_id": op_id},
        )

    cleaning_engine = get_cleaning()
    _mark_placeholder_if_needed(response, cleaning_engine)

    try:
        df = load_original_dataframe(id)
    except FileLoadError as exc:
        return _error_response(exc.status_code, exc.code, exc.message, exc.details)

    preview = cleaning_engine.preview_operation(df, op)
    append_entry(
        session_id=id,
        actor=_resolve_actor(x_actor),
        action="operation_previewed",
        details={"operation_id": op.id, "type": op.type.value},
        rationale=f"Previewed operation '{op.id}' on sample rows.",
    )
    return preview


@router.post(
    "/sessions/{id}/operations/{op_id}/approve",
    response_model=Operation,
    responses=_WORKFLOW_ERRORS,
    description="Approve a proposed cleaning operation so it will run on apply.",
)
def approve_session_operation(
    id: str,
    op_id: str,
    x_actor: str | None = Header(default=None, alias="X-Actor"),
) -> Operation | JSONResponse:
    status = _get_session_status(id)
    if status is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    if status in (SessionStatus.uploaded, SessionStatus.profiled):
        return _error_response(
            409,
            "WORKFLOW_ORDER_ERROR",
            "Run issue detection before approving operations.",
            {"session_id": id, "current_status": status.value},
        )

    existing = load_operation(id, op_id)
    if existing is None:
        return _error_response(
            404,
            "OPERATION_NOT_FOUND",
            f"No operation found with ID '{op_id}' in session '{id}'.",
            {"session_id": id, "operation_id": op_id},
        )

    if existing.status == OperationStatus.applied:
        return _error_response(
            409,
            "OPERATION_ALREADY_APPLIED",
            f"Operation '{op_id}' has already been applied.",
            {"session_id": id, "operation_id": op_id},
        )

    updated = update_operation_status(id, op_id, OperationStatus.approved)
    append_entry(
        session_id=id,
        actor=_resolve_actor(x_actor),
        action="operation_approved",
        details={"operation_id": op_id, "type": existing.type.value, "columns": existing.columns},
        rationale=f"Approved operation '{op_id}'.",
    )
    return updated  # type: ignore[return-value]


@router.post(
    "/sessions/{id}/operations/{op_id}/reject",
    response_model=Operation,
    responses=_WORKFLOW_ERRORS,
    description="Reject a proposed cleaning operation so it will be skipped on apply.",
)
def reject_session_operation(
    id: str,
    op_id: str,
    x_actor: str | None = Header(default=None, alias="X-Actor"),
) -> Operation | JSONResponse:
    status = _get_session_status(id)
    if status is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    if status in (SessionStatus.uploaded, SessionStatus.profiled):
        return _error_response(
            409,
            "WORKFLOW_ORDER_ERROR",
            "Run issue detection before rejecting operations.",
            {"session_id": id, "current_status": status.value},
        )

    existing = load_operation(id, op_id)
    if existing is None:
        return _error_response(
            404,
            "OPERATION_NOT_FOUND",
            f"No operation found with ID '{op_id}' in session '{id}'.",
            {"session_id": id, "operation_id": op_id},
        )

    if existing.status == OperationStatus.applied:
        return _error_response(
            409,
            "OPERATION_ALREADY_APPLIED",
            f"Operation '{op_id}' has already been applied.",
            {"session_id": id, "operation_id": op_id},
        )

    updated = update_operation_status(id, op_id, OperationStatus.rejected)
    append_entry(
        session_id=id,
        actor=_resolve_actor(x_actor),
        action="operation_rejected",
        details={"operation_id": op_id, "type": existing.type.value, "columns": existing.columns},
        rationale=f"Rejected operation '{op_id}'.",
    )
    return updated  # type: ignore[return-value]


@router.post(
    "/sessions/{id}/apply",
    response_model=ApplyResult,
    responses=_WORKFLOW_ERRORS,
    description="Apply ONLY approved operations in order to a copy of the original data and save cleaned.csv.",
)
def apply_session_operations(
    id: str,
    response: Response,
    x_actor: str | None = Header(default=None, alias="X-Actor"),
) -> ApplyResult | JSONResponse:
    status = _get_session_status(id)
    if status is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    if status in (SessionStatus.uploaded, SessionStatus.profiled):
        return _error_response(
            409,
            "WORKFLOW_ORDER_ERROR",
            "Run issue detection and approve at least one operation before applying.",
            {"session_id": id, "current_status": status.value},
        )

    all_ops = load_operations(id)
    approved_ops = [op for op in all_ops if op.status == OperationStatus.approved]
    if not approved_ops:
        return _error_response(
            409,
            "NO_APPROVED_OPERATIONS",
            "No approved operations to apply. Approve at least one operation before calling apply.",
            {"session_id": id},
        )

    profiling_engine = get_profiling()
    cleaning_engine = get_cleaning()
    _mark_placeholder_if_needed(response, profiling_engine, cleaning_engine)

    try:
        original_df = load_original_dataframe(id)
    except FileLoadError as exc:
        return _error_response(exc.status_code, exc.code, exc.message, exc.details)

    issues_before = load_issues(id)
    quality_before = load_quality_snapshot(id, "before")
    if quality_before is None:
        quality_before = save_quality_snapshot(
            id,
            "before",
            profiling_engine.compute_quality(original_df, issues_before, id),
            overwrite=False,
        )

    cleaned_df = cleaning_engine.apply_operations(original_df, approved_ops)
    cleaned_path = Path(settings.STORAGE_DIR) / "sessions" / id / "cleaned.csv"
    cleaned_path.parent.mkdir(parents=True, exist_ok=True)
    cleaned_df.to_csv(cleaned_path, index=False, na_rep="")

    applied_ids: list[str] = []
    for op in approved_ops:
        update_operation_status(id, op.id, OperationStatus.applied)
        applied_ids.append(op.id)

    after_issues = profiling_engine.detect_issues(cleaned_df, id)
    quality_after = profiling_engine.compute_quality(cleaned_df, after_issues, id)

    update_session_status(id, SessionStatus.cleaning)
    append_entry(
        session_id=id,
        actor=_resolve_actor(x_actor),
        action="operations_applied",
        details={
            "applied_operation_ids": applied_ids,
            "rows_before": len(original_df),
            "rows_after": len(cleaned_df),
        },
        rationale=f"Applied {len(applied_ids)} approved operation(s) to a copy of the original file.",
    )

    return ApplyResult(
        session_id=id,
        applied_operation_ids=applied_ids,
        rows_before=len(original_df),
        rows_after=len(cleaned_df),
        quality_before=quality_before,
        quality_after=quality_after,
    )


@router.post(
    "/sessions/{id}/validate",
    response_model=QualityScore,
    responses=_WORKFLOW_ERRORS,
    description="Re-run issue detection and quality scoring on cleaned.csv and store the 'after' snapshot.",
)
def validate_session(
    id: str,
    response: Response,
    x_actor: str | None = Header(default=None, alias="X-Actor"),
) -> QualityScore | JSONResponse:
    status = _get_session_status(id)
    if status is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})

    cleaned_path = Path(settings.STORAGE_DIR) / "sessions" / id / "cleaned.csv"
    if status not in (SessionStatus.cleaning, SessionStatus.validated, SessionStatus.exported) or not cleaned_path.exists():
        return _error_response(
            409,
            "WORKFLOW_ORDER_ERROR",
            "Apply approved operations (POST /api/sessions/{id}/apply) before validating.",
            {"session_id": id, "current_status": status.value},
        )

    profiling_engine = get_profiling()
    _mark_placeholder_if_needed(response, profiling_engine)

    cleaned_df = pd.read_csv(
        cleaned_path,
        dtype=str,
        keep_default_na=False,
        na_values=[""],
    )
    after_issues = profiling_engine.detect_issues(cleaned_df, id)
    quality_after = profiling_engine.compute_quality(cleaned_df, after_issues, id)
    save_quality_snapshot(id, "after", quality_after, overwrite=True)

    update_session_status(id, SessionStatus.validated)
    append_entry(
        session_id=id,
        actor=_resolve_actor(x_actor),
        action="validated",
        details={
            "remaining_issue_count": len(after_issues),
            "composite_score": quality_after.composite,
        },
        rationale="Re-ran detection and quality scoring on cleaned.csv.",
    )
    return quality_after


@router.get(
    "/sessions/{id}/audit",
    response_model=AuditLog,
    responses={404: _WORKFLOW_ERRORS[404]},
    description="Return the tamper-evident hash-chained audit log stored in SQLite for this session.",
)
def get_session_audit(id: str) -> AuditLog | JSONResponse:
    status = _get_session_status(id)
    if status is None:
        return _error_response(404, "SESSION_NOT_FOUND", f"No session found with ID '{id}'.", {"session_id": id})
    return get_audit_log(id)
