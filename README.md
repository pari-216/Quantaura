# Quantaura

Quantaura is a local-first data quality tool: users upload a messy CSV or Excel file, the application profiles it, detects data quality issues, suggests fixes for user approval, and exports a cleaned dataset alongside an audit log. This repository currently contains the Phase 1 backend skeleton (FastAPI app, configuration, SQLite initialization, health check endpoint, and automated tests).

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
      models/__init__.py   # Shared Pydantic models (Phase 2)
      services/__init__.py # Business logic services (later phases)
    tests/
      __init__.py
      test_health.py     # Health endpoint tests using FastAPI TestClient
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
