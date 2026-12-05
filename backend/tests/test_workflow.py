from __future__ import annotations

import sqlite3
import sys
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import PROJECT_ROOT, settings
from app.main import app
from app.models.audit import AuditLog
from app.models.common import ErrorResponse, OperationStatus, SessionStatus
from app.models.dataset import DatasetProfile, SessionInfo
from app.models.issue import Issue
from app.models.operation import ApplyResult, Operation, OperationPreview
from app.models.quality import QualityScore
from app.services.engine_registry import EngineValidationError, get_engine_status, get_profiling


@pytest.fixture
def temp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Point storage and SQLite DB to an isolated temp directory for each test."""
    storage_dir = tmp_path / "storage"
    db_path = storage_dir / "test_quantaura.db"
    monkeypatch.setattr(settings, "STORAGE_DIR", str(storage_dir))
    monkeypatch.setattr(settings, "DB_PATH", str(db_path))
    return storage_dir, db_path


def test_engine_registry_placeholders_real_detection_and_missing_method_error(
    temp_env: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # By default, all 3 engines fall back to placeholders.
    with TestClient(app) as client:
        res = client.get("/api/engine-status")
        assert res.status_code == 200
        assert res.json() == {
            "profiling": "placeholder",
            "cleaning": "placeholder",
            "ai": "placeholder",
        }

    # Drop in a fake RealProfilingEngine with all required methods -> detected as "real".
    fake_profiling_mod = types.ModuleType("app.services.profiling")

    class CompleteRealProfilingEngine:
        def profile_dataset(self, df, session_id):
            return None

        def detect_issues(self, df, session_id):
            return []

        def compute_quality(self, df, issues, session_id):
            return None

        def detect_drift(self, df, recipe):
            return None

    fake_profiling_mod.RealProfilingEngine = CompleteRealProfilingEngine
    monkeypatch.setitem(sys.modules, "app.services.profiling", fake_profiling_mod)

    status = get_engine_status()
    assert status["profiling"] == "real"
    assert status["cleaning"] == "placeholder"
    assert status["ai"] == "placeholder"

    # Drop in a broken RealProfilingEngine missing `detect_drift` -> clear error naming it.
    broken_mod = types.ModuleType("app.services.profiling")

    class IncompleteRealProfilingEngine:
        def profile_dataset(self, df, session_id):
            return None

        def detect_issues(self, df, session_id):
            return []

        def compute_quality(self, df, issues, session_id):
            return None

    broken_mod.RealProfilingEngine = IncompleteRealProfilingEngine
    monkeypatch.setitem(sys.modules, "app.services.profiling", broken_mod)

    with pytest.raises(EngineValidationError, match="detect_drift"):
        get_profiling()


def test_full_workflow_happy_path_and_audit_tampering(temp_env: tuple[Path, Path]) -> None:
    storage_dir, db_path = temp_env
    sample_bytes = (PROJECT_ROOT / "data" / "samples" / "tiny_transactions.csv").read_bytes()

    with TestClient(app) as client:
        # 1. Upload sample file
        up_res = client.post(
            "/api/sessions",
            files={"file": ("tiny_transactions.csv", sample_bytes, "text/csv")},
            headers={"X-Actor": "alice"},
        )
        assert up_res.status_code == 200
        session = SessionInfo.model_validate(up_res.json())
        sid = session.id

        # 2. Profile
        prof_res = client.get(f"/api/sessions/{sid}/profile")
        assert prof_res.status_code == 200
        assert prof_res.headers.get("X-Quantaura-Placeholder") == "true"
        profile = DatasetProfile.model_validate(prof_res.json())
        assert profile.row_count == 15
        assert SessionInfo.model_validate(client.get(f"/api/sessions/{sid}").json()).status == SessionStatus.profiled

        # 3. Issues (also proposes operations)
        iss_res = client.get(f"/api/sessions/{sid}/issues")
        assert iss_res.status_code == 200
        assert iss_res.headers.get("X-Quantaura-Placeholder") == "true"
        issues = [Issue.model_validate(item) for item in iss_res.json()]
        assert len(issues) >= 1
        assert SessionInfo.model_validate(client.get(f"/api/sessions/{sid}").json()).status == SessionStatus.issues_detected

        # 4. Quality baseline ('before' snapshot)
        qual_res = client.get(f"/api/sessions/{sid}/quality")
        assert qual_res.status_code == 200
        assert qual_res.headers.get("X-Quantaura-Placeholder") == "true"
        QualityScore.model_validate(qual_res.json())

        # 5. List operations, approve first, reject second, preview first
        ops_res = client.get(f"/api/sessions/{sid}/operations")
        assert ops_res.status_code == 200
        ops = [Operation.model_validate(item) for item in ops_res.json()]
        assert len(ops) == 2

        approve_res = client.post(f"/api/sessions/{sid}/operations/{ops[0].id}/approve")
        assert approve_res.status_code == 200
        assert Operation.model_validate(approve_res.json()).status == OperationStatus.approved

        reject_res = client.post(f"/api/sessions/{sid}/operations/{ops[1].id}/reject")
        assert reject_res.status_code == 200
        assert Operation.model_validate(reject_res.json()).status == OperationStatus.rejected

        prev_res = client.post(f"/api/sessions/{sid}/operations/{ops[0].id}/preview")
        assert prev_res.status_code == 200
        assert prev_res.headers.get("X-Quantaura-Placeholder") == "true"
        OperationPreview.model_validate(prev_res.json())

        # 6. Apply approved operations
        apply_res = client.post(f"/api/sessions/{sid}/apply")
        assert apply_res.status_code == 200
        assert apply_res.headers.get("X-Quantaura-Placeholder") == "true"
        apply_result = ApplyResult.model_validate(apply_res.json())
        assert apply_result.applied_operation_ids == [ops[0].id]
        assert SessionInfo.model_validate(client.get(f"/api/sessions/{sid}").json()).status == SessionStatus.cleaning

        # Original snapshot is byte-identical; cleaned.csv exists; rejected op stays rejected.
        original_path = storage_dir / "sessions" / sid / "original.csv"
        cleaned_path = storage_dir / "sessions" / sid / "cleaned.csv"
        assert original_path.read_bytes() == sample_bytes
        assert cleaned_path.exists()

        ops_after = [Operation.model_validate(item) for item in client.get(f"/api/sessions/{sid}/operations").json()]
        assert ops_after[0].status == OperationStatus.applied
        assert ops_after[1].status == OperationStatus.rejected

        # 7. Validate cleaned dataset
        val_res = client.post(f"/api/sessions/{sid}/validate")
        assert val_res.status_code == 200
        assert val_res.headers.get("X-Quantaura-Placeholder") == "true"
        QualityScore.model_validate(val_res.json())
        assert SessionInfo.model_validate(client.get(f"/api/sessions/{sid}").json()).status == SessionStatus.validated

        # 8. Audit log has entries for every step and valid hash chain
        audit_res = client.get(f"/api/sessions/{sid}/audit")
        assert audit_res.status_code == 200
        audit_log = AuditLog.model_validate(audit_res.json())
        assert audit_log.chain_valid is True
        actions = [e.action for e in audit_log.entries]
        assert audit_log.entries[0].actor == "alice"
        for expected_action in (
            "upload",
            "profile",
            "issues_detected",
            "operation_proposed",
            "operation_previewed",
            "operation_approved",
            "operation_rejected",
            "operations_applied",
            "validated",
        ):
            assert expected_action in actions

        # Editing a stored entry directly in SQLite breaks chain verification.
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE audit_entries SET rationale = 'Tampered in DB' WHERE session_id = ? AND seq = 2",
            (sid,),
        )
        conn.commit()
        conn.close()

        tampered_audit = AuditLog.model_validate(client.get(f"/api/sessions/{sid}/audit").json())
        assert tampered_audit.chain_valid is False


def test_idempotent_calls_do_not_duplicate_issues_or_operations(temp_env: tuple[Path, Path]) -> None:
    csv_bytes = b"id,amount\n1,10.00\n2,20.00\n"

    with TestClient(app) as client:
        sid = client.post("/api/sessions", files={"file": ("idemp.csv", csv_bytes, "text/csv")}).json()["id"]
        client.get(f"/api/sessions/{sid}/profile")

        first_issues = client.get(f"/api/sessions/{sid}/issues").json()
        first_ops = client.get(f"/api/sessions/{sid}/operations").json()
        # Approve op 0, then re-call /profile and /issues.
        client.post(f"/api/sessions/{sid}/operations/{first_ops[0]['id']}/approve")

        client.get(f"/api/sessions/{sid}/profile")
        second_issues = client.get(f"/api/sessions/{sid}/issues").json()
        second_ops = client.get(f"/api/sessions/{sid}/operations").json()

        assert len(second_issues) == len(first_issues)
        assert len(second_ops) == len(first_ops)
        assert second_ops[0]["status"] == "approved"


def test_out_of_order_calls_return_409_and_unknown_returns_404(temp_env: tuple[Path, Path]) -> None:
    csv_bytes = b"id,amount\n1,10.00\n"

    with TestClient(app) as client:
        # Unknown session -> 404 ErrorResponse
        for call in (
            client.get("/api/sessions/sess_unknown99/profile"),
            client.get("/api/sessions/sess_unknown99/issues"),
            client.get("/api/sessions/sess_unknown99/quality"),
            client.get("/api/sessions/sess_unknown99/operations"),
            client.post("/api/sessions/sess_unknown99/apply"),
            client.post("/api/sessions/sess_unknown99/validate"),
            client.get("/api/sessions/sess_unknown99/audit"),
        ):
            assert call.status_code == 404
            ErrorResponse.model_validate(call.json())

        # Upload session and test out-of-order 409 responses
        sid = client.post("/api/sessions", files={"file": ("order.csv", csv_bytes, "text/csv")}).json()["id"]

        for before_profile_call in (
            client.get(f"/api/sessions/{sid}/issues"),
            client.get(f"/api/sessions/{sid}/quality"),
            client.get(f"/api/sessions/{sid}/operations"),
            client.post(f"/api/sessions/{sid}/apply"),
            client.post(f"/api/sessions/{sid}/validate"),
        ):
            assert before_profile_call.status_code == 409
            ErrorResponse.model_validate(before_profile_call.json())

        # After profile + issues, apply without approving -> 409; validate before apply -> 409.
        client.get(f"/api/sessions/{sid}/profile")
        client.get(f"/api/sessions/{sid}/issues")
        assert client.post(f"/api/sessions/{sid}/apply").status_code == 409
        assert client.post(f"/api/sessions/{sid}/validate").status_code == 409
