from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError

from app.config import PROJECT_ROOT, settings
from app.main import app
from app.models.ai import AIContext, AIExplanation
from app.models.audit import AuditEntry, AuditLog
from app.models.common import DriftType, ErrorResponse, OperationStatus
from app.models.dataset import ColumnProfile, DataPreview, DatasetProfile, SessionInfo
from app.models.drift import DriftItem, DriftReport
from app.models.issue import Issue
from app.models.operation import ApplyResult, Operation, OperationPreview
from app.models.quality import QualityDimension, QualityScore
from app.models.recipe import Recipe, RecipeRunResult
from app.services.audit_hash import verify_chain

EXAMPLES_DIR = PROJECT_ROOT / "docs" / "examples"

EXAMPLE_MODEL_MAP = {
    "ai_context.json": AIContext,
    "ai_explanation.json": AIExplanation,
    "apply_result.json": ApplyResult,
    "audit_entry.json": AuditEntry,
    "audit_log.json": AuditLog,
    "column_profile.json": ColumnProfile,
    "data_preview.json": DataPreview,
    "dataset_profile.json": DatasetProfile,
    "drift_item.json": DriftItem,
    "drift_report.json": DriftReport,
    "error_response.json": ErrorResponse,
    "issue.json": Issue,
    "operation.json": Operation,
    "operation_preview.json": OperationPreview,
    "quality_dimension.json": QualityDimension,
    "quality_score.json": QualityScore,
    "recipe.json": Recipe,
    "recipe_run_result.json": RecipeRunResult,
    "session_info.json": SessionInfo,
}


def test_every_example_json_parses_into_its_model() -> None:
    """Ensure every JSON file in docs/examples/ is mapped and validates against its Pydantic model."""
    actual_files = {p.name for p in EXAMPLES_DIR.glob("*.json")}
    assert actual_files == set(EXAMPLE_MODEL_MAP.keys())

    for filename, model_cls in EXAMPLE_MODEL_MAP.items():
        raw_text = (EXAMPLES_DIR / filename).read_text(encoding="utf-8")
        parsed = model_cls.model_validate_json(raw_text)
        assert parsed is not None

    # Confirm the static audit_log.json also passes real SHA-256 chain verification.
    audit_log = AuditLog.model_validate_json((EXAMPLES_DIR / "audit_log.json").read_text(encoding="utf-8"))
    assert verify_chain(audit_log.entries) is True


def test_model_invariants() -> None:
    """Verify critical contract rules enforced by model validators."""
    with pytest.raises(ValidationError):
        QualityDimension(
            name="validity",
            score=100.0,
            assessed=False,
            weight=0.25,
            explanation="Should fail because assessed=False cannot have a numeric score.",
        )

    with pytest.raises(ValidationError):
        QualityScore(
            session_id="sess_1",
            dimensions=[
                QualityDimension(
                    name="completeness",
                    score=None,
                    assessed=False,
                    weight=1.0,
                    explanation="Not assessed yet.",
                )
            ],
            composite=100.0,
            formula_description="Invalid composite when nothing assessed.",
        )

    with pytest.raises(ValidationError):
        AIContext(
            session_id="sess_1",
            sent_items=[],
            contains_raw_rows=True,
            provider="none",
            ai_enabled=False,
        )


def test_openapi_schema_generates_and_mock_descriptions_are_labeled(tmp_path, monkeypatch) -> None:
    """Verify /openapi.json builds cleanly and every mock endpoint description starts with 'MOCK:'."""
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "storage" / "test.db"))

    with TestClient(app) as client:
        response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == settings.APP_NAME

    mock_operations_checked = 0
    for path_str, path_item in schema["paths"].items():
        if path_str == "/api/health":
            continue
        for method_name, operation in path_item.items():
            if method_name.lower() in {"get", "post", "put", "patch", "delete"}:
                assert operation.get("description", "").startswith("MOCK:"), (
                    f"{method_name.upper()} {path_str} description must start with 'MOCK:'"
                )
                mock_operations_checked += 1

    assert mock_operations_checked == 19


def test_all_mock_endpoints_validate_and_include_mock_header(tmp_path, monkeypatch) -> None:
    """Exercise all 19 mock endpoints, validate bodies against response models, and check headers."""
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "storage" / "test.db"))

    session_id = "sess_tx_jan2026"
    issue_id = "iss_mixed_dates_transaction_date"
    op_id = "op_std_dates_01"
    recipe_id = "rec_monthly_bank_v1"

    with TestClient(app) as client:
        # 1. POST /api/sessions (with dummy upload)
        r = client.post(
            "/api/sessions",
            files={"file": ("bank_transactions_jan_2026.csv", b"transaction_id,amount\nTXN-1,5.0\n", "text/csv")},
        )
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        SessionInfo.model_validate(r.json())

        # 2. GET /api/sessions/{id}
        r = client.get(f"/api/sessions/{session_id}")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        SessionInfo.model_validate(r.json())

        # 3. GET /api/sessions/{id}/preview?limit=2
        r = client.get(f"/api/sessions/{session_id}/preview?limit=2")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        preview = DataPreview.model_validate(r.json())
        assert len(preview.rows) == 2

        # 4. GET /api/sessions/{id}/profile
        r = client.get(f"/api/sessions/{session_id}/profile")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        DatasetProfile.model_validate(r.json())

        # 5. GET /api/sessions/{id}/quality
        r = client.get(f"/api/sessions/{session_id}/quality")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        QualityScore.model_validate(r.json())

        # 6. GET /api/sessions/{id}/issues
        r = client.get(f"/api/sessions/{session_id}/issues")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        TypeAdapter(list[Issue]).validate_python(r.json())

        # 7. GET /api/sessions/{id}/issues/{issue_id}/explanation
        r = client.get(f"/api/sessions/{session_id}/issues/{issue_id}/explanation")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        AIExplanation.model_validate(r.json())

        # 8. GET /api/sessions/{id}/operations
        r = client.get(f"/api/sessions/{session_id}/operations")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        TypeAdapter(list[Operation]).validate_python(r.json())

        # 9. POST /api/sessions/{id}/operations/{op_id}/preview
        r = client.post(f"/api/sessions/{session_id}/operations/{op_id}/preview")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        OperationPreview.model_validate(r.json())

        # 10. POST /api/sessions/{id}/operations/{op_id}/approve
        r = client.post(f"/api/sessions/{session_id}/operations/{op_id}/approve")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        approved = Operation.model_validate(r.json())
        assert approved.status == OperationStatus.approved

        # 11. POST /api/sessions/{id}/operations/{op_id}/reject
        r = client.post(f"/api/sessions/{session_id}/operations/{op_id}/reject")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        rejected = Operation.model_validate(r.json())
        assert rejected.status == OperationStatus.rejected

        # 12. POST /api/sessions/{id}/apply
        r = client.post(f"/api/sessions/{session_id}/apply")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        ApplyResult.model_validate(r.json())

        # 13. POST /api/sessions/{id}/validate
        r = client.post(f"/api/sessions/{session_id}/validate")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        QualityScore.model_validate(r.json())

        # 14. GET /api/sessions/{id}/audit
        r = client.get(f"/api/sessions/{session_id}/audit")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        audit_log = AuditLog.model_validate(r.json())
        assert audit_log.chain_valid is True
        assert verify_chain(audit_log.entries) is True

        # 15. GET /api/sessions/{id}/export?kind=cleaned|report|audit
        for kind in ("cleaned", "report", "audit"):
            r = client.get(f"/api/sessions/{session_id}/export?kind={kind}")
            assert r.status_code == 200
            assert r.headers.get("X-Quantaura-Mock") == "true"
            body = r.json()
            assert body["kind"] == kind
            assert body["session_id"] == session_id

        # 16. GET /api/ai/context/{session_id}
        r = client.get(f"/api/ai/context/{session_id}")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        ai_ctx = AIContext.model_validate(r.json())
        assert ai_ctx.contains_raw_rows is False

        # 17. POST /api/recipes
        r = client.post("/api/recipes", json={"session_id": session_id, "name": "Monthly Bank"})
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        Recipe.model_validate(r.json())

        # 18. GET /api/recipes
        r = client.get("/api/recipes")
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        TypeAdapter(list[Recipe]).validate_python(r.json())

        # 19. POST /api/recipes/{id}/run
        r = client.post(
            f"/api/recipes/{recipe_id}/run",
            files={"file": ("bank_transactions_feb_2026.csv", b"transaction_id,branch_city\nTXN-2,Austin\n", "text/csv")},
        )
        assert r.status_code == 200
        assert r.headers.get("X-Quantaura-Mock") == "true"
        run_res = RecipeRunResult.model_validate(r.json())
        assert run_res.drift.has_drift is True
        assert any(item.type == DriftType.column_renamed for item in run_res.drift.items)

        # 404 ErrorResponse checks (still include X-Quantaura-Mock: true)
        for missing_call in (
            client.get("/api/sessions/sess_does_not_exist"),
            client.get(f"/api/sessions/{session_id}/issues/iss_missing/explanation"),
            client.post(f"/api/sessions/{session_id}/operations/op_missing/approve"),
            client.get("/api/ai/context/sess_does_not_exist"),
            client.post("/api/recipes/rec_missing/run"),
        ):
            assert missing_call.status_code == 404
            assert missing_call.headers.get("X-Quantaura-Mock") == "true"
            ErrorResponse.model_validate(missing_call.json())
