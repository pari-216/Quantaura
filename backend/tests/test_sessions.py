from __future__ import annotations

import io
import sqlite3
from pathlib import Path

import openpyxl
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import init_db
from app.main import app
from app.models.common import ErrorResponse, SessionStatus
from app.models.dataset import DataPreview, SessionInfo
from app.services.file_loader import load_original_dataframe


def _make_xlsx_bytes(sheets: dict[str, list[list[object]]]) -> bytes:
    """Create an in-memory .xlsx workbook from a dict of {sheet_name: rows}."""
    wb = openpyxl.Workbook()
    first = True
    for sheet_name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(title=sheet_name)
        if first:
            ws.title = sheet_name
            first = False
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


@pytest.fixture
def temp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Point storage and SQLite DB to an isolated temp directory for each test."""
    storage_dir = tmp_path / "storage"
    db_path = storage_dir / "test_quantaura.db"
    monkeypatch.setattr(settings, "STORAGE_DIR", str(storage_dir))
    monkeypatch.setattr(settings, "DB_PATH", str(db_path))
    return storage_dir, db_path


def test_csv_upload_preview_preserves_exact_text_and_snapshot(temp_env: tuple[Path, Path]) -> None:
    storage_dir, _ = temp_env
    csv_bytes = (
        b"id,date_str,code,note\n"
        b"1,03/04/2026,00123,N/A\n"
        b"2,2026-04-05,,  padded  \n"
    )

    with TestClient(app) as client:
        res = client.post("/api/sessions", files={"file": ("sample.csv", csv_bytes, "text/csv")})
        assert res.status_code == 200
        assert "X-Quantaura-Mock" not in res.headers

        session = SessionInfo.model_validate(res.json())
        assert session.id.startswith("sess_")
        assert len(session.id) == 15
        assert session.status == SessionStatus.uploaded
        assert session.row_count == 2
        assert session.column_count == 4
        assert session.encoding == "utf-8"
        assert session.delimiter == ","
        assert session.file_size_bytes == len(csv_bytes)

        # Original snapshot on disk must be byte-for-byte identical to the upload.
        saved_file = storage_dir / "sessions" / session.id / "original.csv"
        assert saved_file.exists()
        assert saved_file.read_bytes() == csv_bytes

        # Preview preserves "03/04/2026", "00123", "N/A", padding, and turns "" into null.
        prev_res = client.get(f"/api/sessions/{session.id}/preview")
        assert prev_res.status_code == 200
        preview = DataPreview.model_validate(prev_res.json())
        assert preview.columns == ["id", "date_str", "code", "note"]
        assert preview.total_rows == 2
        assert preview.rows[0] == ["1", "03/04/2026", "00123", "N/A"]
        assert preview.rows[1] == ["2", "2026-04-05", None, "  padded  "]

        # load_original_dataframe keeps every value as exact string (including "N/A").
        df = load_original_dataframe(session.id)
        assert df.loc[0, "date_str"] == "03/04/2026"
        assert df.loc[0, "code"] == "00123"
        assert df.loc[0, "note"] == "N/A"
        assert pd.isna(df.loc[1, "code"])


def test_semicolon_and_latin1_csv_upload(temp_env: tuple[Path, Path]) -> None:
    semicolon_bytes = "id;city;amount\n1;Austin;12.50\n2;Paris;40.00\n".encode("utf-8")
    latin1_bytes = "id,city,merchant\n1,São Paulo,Café Central\n2,Zürich,Bäckerei\n".encode("latin-1")

    with TestClient(app) as client:
        r1 = client.post("/api/sessions", files={"file": ("semi.csv", semicolon_bytes, "text/csv")})
        assert r1.status_code == 200
        s1 = SessionInfo.model_validate(r1.json())
        assert s1.delimiter == ";"
        assert s1.encoding == "utf-8"

        p1 = DataPreview.model_validate(client.get(f"/api/sessions/{s1.id}/preview").json())
        assert p1.columns == ["id", "city", "amount"]
        assert p1.rows[0] == ["1", "Austin", "12.50"]

        r2 = client.post("/api/sessions", files={"file": ("latin.csv", latin1_bytes, "text/csv")})
        assert r2.status_code == 200
        s2 = SessionInfo.model_validate(r2.json())
        assert s2.encoding == "latin-1"

        p2 = DataPreview.model_validate(client.get(f"/api/sessions/{s2.id}/preview").json())
        assert p2.rows[0] == ["1", "São Paulo", "Café Central"]


def test_xlsx_upload_multiple_sheets_warning_and_sheet_selection(temp_env: tuple[Path, Path]) -> None:
    xlsx_bytes = _make_xlsx_bytes(
        {
            "EmptyFirst": [],
            "January": [
                ["tx_id", "amount"],
                ["TX-1", "10.50"],
            ],
            "February": [
                ["tx_id", "amount"],
                ["TX-2", "99.00"],
                ["TX-3", "42.00"],
            ],
        }
    )

    with TestClient(app) as client:
        res = client.post(
            "/api/sessions",
            files={
                "file": (
                    "multi.xlsx",
                    xlsx_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        assert res.status_code == 200
        session = SessionInfo.model_validate(res.json())
        assert session.sheet_names == ["EmptyFirst", "January", "February"]
        assert session.row_count == 1
        assert any("sheets" in w.lower() and "January" in w for w in session.warnings)

        # Default preview loads first non-empty sheet ("January").
        p_jan = DataPreview.model_validate(client.get(f"/api/sessions/{session.id}/preview").json())
        assert p_jan.rows == [["TX-1", "10.50"]]

        # ?sheet=February selects the February sheet.
        p_feb = DataPreview.model_validate(
            client.get(f"/api/sessions/{session.id}/preview?sheet=February").json()
        )
        assert p_feb.total_rows == 2
        assert p_feb.rows[0] == ["TX-2", "99.00"]


def test_duplicate_and_blank_headers_renamed_with_warnings(temp_env: tuple[Path, Path]) -> None:
    csv_bytes = b"amount,,amount,,amount\n10,a,20,b,30\n"

    with TestClient(app) as client:
        res = client.post("/api/sessions", files={"file": ("headers.csv", csv_bytes, "text/csv")})
        assert res.status_code == 200
        session = SessionInfo.model_validate(res.json())
        assert len(session.warnings) == 4

        preview = DataPreview.model_validate(client.get(f"/api/sessions/{session.id}/preview").json())
        assert preview.columns == ["amount", "unnamed_1", "amount_2", "unnamed_2", "amount_3"]
        assert preview.rows == [["10", "a", "20", "b", "30"]]


def test_upload_rejections_return_error_response_and_leave_no_orphan_folders(
    temp_env: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage_dir, _ = temp_env
    sessions_root = storage_dir / "sessions"

    with TestClient(app) as client:
        # 1. Wrong extension -> 400
        r_ext = client.post("/api/sessions", files={"file": ("notes.txt", b"a,b\n1,2\n", "text/plain")})
        assert r_ext.status_code == 400
        ErrorResponse.model_validate(r_ext.json())

        # 2. Empty file -> 400
        r_empty = client.post("/api/sessions", files={"file": ("empty.csv", b"", "text/csv")})
        assert r_empty.status_code == 400
        ErrorResponse.model_validate(r_empty.json())

        # 3. Text file renamed to .xlsx -> 422
        r_fake_xlsx = client.post(
            "/api/sessions",
            files={"file": ("fake.xlsx", b"id,amount\n1,5.0\n", "application/octet-stream")},
        )
        assert r_fake_xlsx.status_code == 422
        err_fake = ErrorResponse.model_validate(r_fake_xlsx.json())
        assert "Traceback" not in err_fake.message

        # 4. File over size limit -> 413
        monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
        oversized = b"col\n" + (b"x" * (1024 * 1024 + 100))
        r_big = client.post("/api/sessions", files={"file": ("big.csv", oversized, "text/csv")})
        assert r_big.status_code == 413
        ErrorResponse.model_validate(r_big.json())

        # 5. Too many rows -> 413
        monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 25)
        monkeypatch.setattr(settings, "MAX_ROWS", 3)
        too_many_rows = b"col\n1\n2\n3\n4\n"
        r_rows = client.post("/api/sessions", files={"file": ("many.csv", too_many_rows, "text/csv")})
        assert r_rows.status_code == 413
        ErrorResponse.model_validate(r_rows.json())

    # None of the failed uploads should leave behind a broken session folder.
    if sessions_root.exists():
        assert list(sessions_root.iterdir()) == []


def test_list_delete_and_unknown_session_404(temp_env: tuple[Path, Path]) -> None:
    storage_dir, db_path = temp_env

    with TestClient(app) as client:
        r1 = client.post("/api/sessions", files={"file": ("first.csv", b"a\n1\n", "text/csv")})
        r2 = client.post("/api/sessions", files={"file": ("second.csv", b"a\n2\n", "text/csv")})
        s1 = SessionInfo.model_validate(r1.json())
        s2 = SessionInfo.model_validate(r2.json())

        # List sessions returns newest first.
        listed = client.get("/api/sessions")
        assert listed.status_code == 200
        ids = [item["id"] for item in listed.json()]
        assert ids == [s2.id, s1.id]

        # Get by ID works.
        got = client.get(f"/api/sessions/{s1.id}")
        assert got.status_code == 200
        assert SessionInfo.model_validate(got.json()).id == s1.id

        # Delete removes folder and DB row.
        deleted = client.delete(f"/api/sessions/{s1.id}")
        assert deleted.status_code == 200
        assert not (storage_dir / "sessions" / s1.id).exists()

        conn = sqlite3.connect(db_path)
        row = conn.execute("SELECT id FROM sessions WHERE id = ?", (s1.id,)).fetchone()
        conn.close()
        assert row is None

        # Unknown session IDs return 404 ErrorResponse across endpoints.
        for resp in (
            client.get("/api/sessions/sess_doesnotexist"),
            client.get("/api/sessions/sess_doesnotexist/preview"),
            client.delete("/api/sessions/sess_doesnotexist"),
        ):
            assert resp.status_code == 404
            ErrorResponse.model_validate(resp.json())


def test_init_db_safely_migrates_legacy_sessions_table(tmp_path: Path) -> None:
    """Verify init_db adds missing Phase 3 columns without losing Phase 1 rows."""
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, filename TEXT, created_at TEXT, status TEXT)")
    conn.execute(
        "INSERT INTO sessions (id, filename, created_at, status) VALUES (?, ?, ?, ?)",
        ("sess_legacy0001", "old.csv", "2026-01-01T00:00:00+00:00", "uploaded"),
    )
    conn.commit()
    conn.close()

    # Run twice to prove repeatability.
    init_db(str(db_path))
    init_db(str(db_path))

    conn = sqlite3.connect(db_path)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()}
    legacy_row = conn.execute("SELECT id, filename FROM sessions WHERE id = 'sess_legacy0001'").fetchone()
    conn.close()

    assert {"row_count", "column_count", "sheet_name", "file_type", "file_size_bytes", "encoding", "delimiter", "warnings"}.issubset(cols)
    assert legacy_row == ("sess_legacy0001", "old.csv")
