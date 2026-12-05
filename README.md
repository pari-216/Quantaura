# Quantaura

Quantaura is a local-first data quality tool: users upload a messy CSV or Excel file, the application profiles it, detects data quality issues, suggests fixes for user approval, and exports a cleaned dataset alongside an audit log. This repository contains the backend skeleton, shared Pydantic v2 data contract, Phase 2 mock endpoints, and Phase 3 real file upload, session storage, and preview endpoints.

## Prerequisites

- **Python 3.11+** installed and available on your PATH (`python --version` or `python3 --version`)
- **Git**

## Getting Started

All backend commands below assume you start in the `quantaura` repository root.

### Windows (PowerShell or Command Prompt)

1. **Create and activate a virtual environment** (inside `backend/`):
   ```powershell
   cd backend
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   ```
   *(If using Command Prompt `cmd.exe`, activate with `.venv\Scripts\activate.bat` instead.)*

2. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```

3. **Run the API server** (from the `backend` folder):
   ```powershell
   uvicorn app.main:app --reload --port 8000
   ```

4. **Run the tests** (from the `backend` folder):
   ```powershell
   pytest
   ```

5. **Open the interactive API docs:**
   Visit http://localhost:8000/docs in your browser while the server is running.

---

### Mac / Linux (bash / zsh)

1. **Create and activate a virtual environment** (inside `backend/`):
   ```bash
   cd backend
   python3 -m venv .venv
   source .venv/bin/activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Run the API server** (from the `backend` folder):
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```

4. **Run the tests** (from the `backend` folder):
   ```bash
   pytest
   ```

5. **Open the interactive API docs:**
   Visit http://localhost:8000/docs in your browser while the server is running.

## Trying the Upload

A small sample CSV is included at `data/samples/tiny_transactions.csv` (~15 rows with a few blank cells and mixed date formats). Note: this is a tiny test file for manual testing only, not the official demo dataset (which Member 6 owns).

1. Start the server (`uvicorn app.main:app --reload --port 8000` from `backend/`) and open http://localhost:8000/docs.
2. Expand **`POST /api/sessions`**, click **Try it out**, choose `data/samples/tiny_transactions.csv`, and click **Execute**.
3. Copy the `"id"` value from the response (for example `sess_ab12cd34ef`).
4. Expand **`GET /api/sessions/{id}/preview`**, click **Try it out**, paste the session `id`, and click **Execute** to see the exact original rows (`null` where cells are empty).

## Project Structure

```text
quantaura/
  backend/
    app/
      __init__.py
      main.py            # FastAPI app, CORS, lifespan startup, router registration
      config.py          # Settings loaded from environment variables with defaults
      db.py              # SQLite connection helper and init_db() schema setup
      routers/
        __init__.py
        health.py        # GET /api/health endpoint
        sessions.py      # Real upload, list, get, preview, and delete session endpoints
        mock_contract.py # Phase 2 mock endpoints for downstream features
      models/            # Shared Pydantic v2 contract models
      services/
        __init__.py
        file_loader.py   # Safe upload, encoding/delimiter/sheet detection, all-text DataFrame loader
        audit_hash.py    # Real SHA-256 hash-chain helper for audit logs
    tests/
      __init__.py
      test_health.py     # Health endpoint tests
      test_contract.py   # Contract & mock endpoint tests
      test_audit_hash.py # Audit hash chain tests
      test_sessions.py   # Real upload, storage, parsing, preview, and delete tests
    storage/             # Runtime folder for uploads and quantaura.db (git-ignored)
    requirements.txt     # Python dependencies with minimum versions
    .env.example         # Example environment variable configuration
  data/
    samples/             # Sample datasets for local testing and demos
  docs/                  # Project documentation
  .gitignore
  README.md
```

## Team Rules

- **Work on branches:** Always create a dedicated feature or fix branch from `main` (for example, `feat/csv-upload` or `fix/health-check`).
- **Open pull requests:** When your work is ready and tests pass, push your branch and open a Pull Request for review.
- **Never push directly to `main`:** All changes must go through a Pull Request.
