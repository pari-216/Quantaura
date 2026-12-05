from __future__ import annotations

import csv
import io
import os
import re
import secrets
import shutil
import stat
import string
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
from fastapi import UploadFile

from app.config import settings

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
_SUPPORTED_DELIMITERS = (",", ";", "\t", "|")
_SESSION_ID_PATTERN = re.compile(r"^sess_[a-z0-9]+$")


class FileLoadError(Exception):
    """Structured error raised when an uploaded file or session cannot be loaded."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


@dataclass
class ParsedFileMetadata:
    """Summary metadata discovered while validating and reading an uploaded file."""

    session_id: str
    file_path: Path
    display_filename: str
    file_type: str
    file_size_bytes: int
    row_count: int
    column_count: int
    sheet_name: str | None
    sheet_names: list[str]
    encoding: str | None
    delimiter: str | None
    warnings: list[str]


def _generate_session_id() -> str:
    """Generate a session ID like 'sess_a1b2c3d4e5' (10 lowercase letters/digits)."""
    alphabet = string.ascii_lowercase + string.digits
    suffix = "".join(secrets.choice(alphabet) for _ in range(10))
    return f"sess_{suffix}"


def get_session_dir(session_id: str) -> Path:
    """Return the storage directory for a session, blocking path-traversal characters."""
    if not _SESSION_ID_PATTERN.match(session_id):
        raise FileLoadError(404, "SESSION_NOT_FOUND", f"No session found with ID '{session_id}'.", {"session_id": session_id})
    return Path(settings.STORAGE_DIR) / "sessions" / session_id


def _handle_remove_readonly(func: Any, path: str, exc_info: Any) -> None:
    """Clear the Windows read-only flag so shutil.rmtree can delete original snapshot files."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def delete_session_files(session_id: str) -> None:
    """Delete a session's storage directory and all files inside it."""
    if not _SESSION_ID_PATTERN.match(session_id):
        return
    session_dir = Path(settings.STORAGE_DIR) / "sessions" / session_id
    if session_dir.exists():
        shutil.rmtree(session_dir, onerror=_handle_remove_readonly)


def _find_original_file(session_id: str) -> tuple[Path, str]:
    """Locate original.csv or original.xlsx inside the session folder."""
    session_dir = get_session_dir(session_id)
    for ext, file_type in ((".csv", "csv"), (".xlsx", "xlsx")):
        candidate = session_dir / f"original{ext}"
        if candidate.exists():
            return candidate, file_type
    raise FileLoadError(
        404,
        "SESSION_NOT_FOUND",
        f"No session found with ID '{session_id}'.",
        {"session_id": session_id},
    )


def _clean_headers(raw_headers: list[Any]) -> tuple[list[str], list[str]]:
    """
    Clean column header names only (never cell values).

    - Blank headers become 'unnamed_1', 'unnamed_2', ...
    - Duplicate headers get suffixes '_2', '_3', ...
    - Every rename adds a plain-English warning explaining the original header.
    """
    if not raw_headers or all(h is None or str(h).strip() == "" for h in raw_headers):
        raise FileLoadError(
            400,
            "NO_HEADER_ROW",
            "The uploaded file does not have a valid header row.",
        )

    cleaned: list[str] = []
    warnings: list[str] = []
    used_names: set[str] = set()
    unnamed_counter = 1

    for idx, raw_val in enumerate(raw_headers, start=1):
        text = "" if raw_val is None else str(raw_val)
        if text.strip() == "":
            candidate = f"unnamed_{unnamed_counter}"
            while candidate in used_names:
                unnamed_counter += 1
                candidate = f"unnamed_{unnamed_counter}"
            unnamed_counter += 1
            used_names.add(candidate)
            cleaned.append(candidate)
            warnings.append(
                f"Blank column header at position {idx} was renamed to '{candidate}'."
            )
            continue

        if text in used_names:
            suffix = 2
            candidate = f"{text}_{suffix}"
            while candidate in used_names:
                suffix += 1
                candidate = f"{text}_{suffix}"
            used_names.add(candidate)
            cleaned.append(candidate)
            warnings.append(
                f"Duplicate column header '{text}' at position {idx} was renamed to '{candidate}'."
            )
            continue

        used_names.add(text)
        cleaned.append(text)

    return cleaned, warnings


def _detect_csv_encoding(raw_bytes: bytes) -> tuple[str, str]:
    """Try utf-8-sig (if BOM), utf-8, then latin-1 and return (encoding_name, decoded_text)."""
    if b"\x00" in raw_bytes:
        raise FileLoadError(
            422,
            "UNREADABLE_CSV",
            "This file contains binary bytes and does not look like valid CSV text.",
        )

    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        try:
            return "utf-8-sig", raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass

    for encoding in ("utf-8", "latin-1"):
        try:
            return encoding, raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue

    raise FileLoadError(
        422,
        "UNREADABLE_CSV",
        "This CSV file could not be decoded as text. Try saving it as UTF-8 CSV.",
    )


def _detect_csv_delimiter(sample_text: str) -> str:
    """Detect CSV delimiter (comma, semicolon, tab, pipe) from the first few KB."""
    sample = sample_text[:8192]
    non_empty_lines = [line for line in sample.splitlines() if line.strip()]
    if not non_empty_lines:
        return ","

    snippet = "\n".join(non_empty_lines[:20])
    try:
        dialect = csv.Sniffer().sniff(snippet, delimiters="".join(_SUPPORTED_DELIMITERS))
        if dialect.delimiter in _SUPPORTED_DELIMITERS:
            return dialect.delimiter
    except csv.Error:
        pass
    return ","


def _read_csv_dataframe(
    file_path: Path,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Read a CSV file into an all-text DataFrame plus encoding/delimiter/warnings metadata."""
    raw_bytes = file_path.read_bytes()
    encoding, text = _detect_csv_encoding(raw_bytes)
    if text.strip() == "":
        raise FileLoadError(400, "EMPTY_FILE", "The uploaded CSV file is empty.")

    delimiter = _detect_csv_delimiter(text)

    try:
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        raw_headers = next(reader, None)
    except csv.Error as exc:
        raise FileLoadError(
            422,
            "UNREADABLE_CSV",
            "This CSV file looks damaged and could not be parsed.",
        ) from exc

    if raw_headers is None:
        raise FileLoadError(400, "EMPTY_FILE", "The uploaded CSV file is empty.")

    cleaned_headers, warnings = _clean_headers(raw_headers)
    if len(cleaned_headers) > settings.MAX_COLUMNS:
        raise FileLoadError(
            413,
            "TOO_MANY_COLUMNS",
            f"File has {len(cleaned_headers)} columns, which exceeds the limit of {settings.MAX_COLUMNS}.",
            {"column_count": len(cleaned_headers), "max_columns": settings.MAX_COLUMNS},
        )

    try:
        # dtype=str + keep_default_na=False + na_values=[""] keeps "N/A", "null", "00123",
        # and date strings untouched while converting only truly empty cells to missing (NaN).
        df = pd.read_csv(
            file_path,
            sep=delimiter,
            encoding=encoding,
            dtype=str,
            keep_default_na=False,
            na_values=[""],
            header=0,
            names=cleaned_headers,
        )
    except (pd.errors.ParserError, UnicodeDecodeError, csv.Error) as exc:
        raise FileLoadError(
            422,
            "UNREADABLE_CSV",
            "This CSV file looks damaged or has inconsistent columns.",
        ) from exc

    if len(df) > settings.MAX_ROWS:
        raise FileLoadError(
            413,
            "TOO_MANY_ROWS",
            f"File has {len(df)} rows, which exceeds the limit of {settings.MAX_ROWS}.",
            {"row_count": len(df), "max_rows": settings.MAX_ROWS},
        )

    meta = {
        "encoding": encoding,
        "delimiter": delimiter,
        "sheet_name": None,
        "sheet_names": [],
        "warnings": warnings,
    }
    return df, meta


def _validate_xlsx_zip_structure(file_path: Path) -> None:
    """Confirm the .xlsx file is actually a valid ZIP containing OOXML workbook files."""
    if not zipfile.is_zipfile(file_path):
        raise FileLoadError(
            422,
            "CORRUPTED_OR_INVALID_XLSX",
            "This file looks damaged. Try re-saving it as CSV.",
        )
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            names = set(zf.namelist())
    except zipfile.BadZipFile as exc:
        raise FileLoadError(
            422,
            "CORRUPTED_OR_INVALID_XLSX",
            "This file looks damaged. Try re-saving it as CSV.",
        ) from exc

    if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
        raise FileLoadError(
            422,
            "CORRUPTED_OR_INVALID_XLSX",
            "This file is not a valid .xlsx workbook. Try re-saving it as CSV.",
        )


def _sheet_has_data(worksheet: Any) -> bool:
    """Return True if an openpyxl worksheet contains at least one non-empty cell."""
    for row in worksheet.iter_rows(values_only=True):
        if any(cell is not None and str(cell) != "" for cell in row):
            return True
    return False


def _cell_to_text(value: Any) -> str | None:
    """Convert an openpyxl cell value to exact string, or None if truly empty."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        return value
    return str(value)


def _read_xlsx_dataframe(
    file_path: Path,
    sheet: str | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Read an .xlsx sheet into an all-text DataFrame plus sheet/warnings metadata."""
    _validate_xlsx_zip_structure(file_path)

    wb = None
    try:
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        sheet_names = list(wb.sheetnames)
        if not sheet_names:
            raise FileLoadError(400, "EMPTY_FILE", "This Excel workbook contains no sheets.")

        if sheet is not None:
            if sheet not in sheet_names:
                raise FileLoadError(
                    400,
                    "SHEET_NOT_FOUND",
                    f"Sheet '{sheet}' was not found. Available sheets: {', '.join(sheet_names)}.",
                    {"sheet": sheet, "available_sheets": sheet_names},
                )
            selected_sheet = sheet
        else:
            selected_sheet = next(
                (name for name in sheet_names if _sheet_has_data(wb[name])),
                None,
            )
            if selected_sheet is None:
                raise FileLoadError(400, "EMPTY_FILE", "The uploaded Excel file is empty.")

        ws = wb[selected_sheet]
        rows_iter = ws.iter_rows(values_only=True)
        first_row = next(rows_iter, None)
        if first_row is None:
            raise FileLoadError(400, "EMPTY_FILE", f"Sheet '{selected_sheet}' is empty.")

        raw_headers = list(first_row)
        # Drop trailing empty header cells that Excel sometimes includes in sheet dimensions
        # only if they are at the very end of the header row.
        while raw_headers and (raw_headers[-1] is None or str(raw_headers[-1]).strip() == ""):
            raw_headers.pop()

        cleaned_headers, warnings = _clean_headers(raw_headers)
        if len(sheet_names) > 1:
            warnings.insert(
                0,
                f"Workbook has {len(sheet_names)} sheets ({', '.join(sheet_names)}); loaded '{selected_sheet}'.",
            )

        if len(cleaned_headers) > settings.MAX_COLUMNS:
            raise FileLoadError(
                413,
                "TOO_MANY_COLUMNS",
                f"Sheet has {len(cleaned_headers)} columns, which exceeds the limit of {settings.MAX_COLUMNS}.",
                {"column_count": len(cleaned_headers), "max_columns": settings.MAX_COLUMNS},
            )

        col_count = len(cleaned_headers)
        data_rows: list[list[str | None]] = []
        for raw_row in rows_iter:
            converted = [_cell_to_text(cell) for cell in list(raw_row)[:col_count]]
            if len(converted) < col_count:
                converted.extend([None] * (col_count - len(converted)))
            data_rows.append(converted)
            if len(data_rows) > settings.MAX_ROWS:
                raise FileLoadError(
                    413,
                    "TOO_MANY_ROWS",
                    f"Sheet exceeds the maximum allowed row count of {settings.MAX_ROWS}.",
                    {"max_rows": settings.MAX_ROWS},
                )

        # Trim completely blank trailing rows that Excel sometimes appends at the bottom.
        while data_rows and all(cell is None for cell in data_rows[-1]):
            data_rows.pop()

        df = pd.DataFrame(data_rows, columns=cleaned_headers, dtype=object)
    except FileLoadError:
        raise
    except Exception as exc:
        raise FileLoadError(
            422,
            "CORRUPTED_OR_INVALID_XLSX",
            "This file looks damaged. Try re-saving it as CSV.",
        ) from exc
    finally:
        if wb is not None:
            wb.close()

    meta = {
        "encoding": None,
        "delimiter": None,
        "sheet_name": selected_sheet,
        "sheet_names": sheet_names,
        "warnings": warnings,
    }
    return df, meta


async def save_upload(upload_file: UploadFile) -> tuple[str, Path]:
    """
    Validate and store an uploaded CSV/XLSX file safely as a read-only original snapshot.

    Returns (session_id, saved_file_path). Cleans up the session folder if anything fails.
    """
    raw_name = upload_file.filename or ""
    display_name = Path(raw_name).name
    ext = Path(display_name).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise FileLoadError(
            400,
            "UNSUPPORTED_FILE_TYPE",
            f"Unsupported file type '{ext or 'none'}'. Only .csv and .xlsx files are allowed.",
            {"allowed_extensions": sorted(ALLOWED_EXTENSIONS)},
        )

    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    chunks: list[bytes] = []
    total_bytes = 0

    while True:
        chunk = await upload_file.read(1024 * 1024)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > max_bytes:
            raise FileLoadError(
                413,
                "FILE_TOO_LARGE",
                f"File exceeds the {settings.MAX_UPLOAD_MB} MB upload limit.",
                {"max_upload_mb": settings.MAX_UPLOAD_MB},
            )
        chunks.append(chunk)

    if total_bytes == 0:
        raise FileLoadError(400, "EMPTY_FILE", "The uploaded file is empty.")

    raw_bytes = b"".join(chunks)
    session_id = _generate_session_id()
    session_dir = Path(settings.STORAGE_DIR) / "sessions" / session_id
    dest_path = session_dir / f"original{ext}"

    try:
        session_dir.mkdir(parents=True, exist_ok=True)
        # Write exact uploaded bytes and lock the snapshot read-only.
        dest_path.write_bytes(raw_bytes)
        os.chmod(dest_path, 0o444)

        # Validate content, headers, and row/column limits immediately so broken uploads
        # never leave behind orphan folders.
        load_original_dataframe(session_id)
    except Exception:
        delete_session_files(session_id)
        raise

    return session_id, dest_path


def inspect_session_upload(session_id: str, display_filename: str, sheet: str | None = None) -> ParsedFileMetadata:
    """Read an already-saved session file and return its full ParsedFileMetadata."""
    file_path, file_type = _find_original_file(session_id)
    if file_type == "csv":
        df, meta = _read_csv_dataframe(file_path)
    else:
        df, meta = _read_xlsx_dataframe(file_path, sheet=sheet)

    return ParsedFileMetadata(
        session_id=session_id,
        file_path=file_path,
        display_filename=display_filename,
        file_type=file_type,
        file_size_bytes=file_path.stat().st_size,
        row_count=len(df),
        column_count=len(df.columns),
        sheet_name=meta["sheet_name"],
        sheet_names=meta["sheet_names"],
        encoding=meta["encoding"],
        delimiter=meta["delimiter"],
        warnings=meta["warnings"],
    )


def load_original_dataframe(session_id: str, sheet: str | None = None) -> pd.DataFrame:
    """
    Load the untouched original snapshot for a session as an all-text pandas DataFrame.

    Every non-empty value is kept as exact text (for example '03/04/2026', '00123',
    'N/A', 'null'). Only truly empty cells become missing (NaN/None).
    """
    file_path, file_type = _find_original_file(session_id)
    if file_type == "csv":
        df, _ = _read_csv_dataframe(file_path)
        return df
    df, _ = _read_xlsx_dataframe(file_path, sheet=sheet)
    return df
