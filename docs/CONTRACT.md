# Quantaura API & Data Contract

This document is the shared agreement for all 6 team members building **Quantaura**. The Pydantic models in `backend/app/models/` and the example JSON files in `docs/examples/` define the exact shapes the backend returns and the frontend consumes.

> **Contract Change Rule:** Changes to `backend/app/models` require a pull request, a note in `CONTRACT.md` and a message in the team chat.

---

## 1. The Quantaura Lifecycle

Every dataset moves through a predictable, human-in-the-loop workflow:

```text
upload -> profile -> issues -> operations -> approve -> apply -> validate -> save recipe -> re-run
```

1. **Upload (`SessionInfo`):** A user uploads a CSV or Excel file. Quantaura creates a session (`uploaded`).
2. **Profile (`DatasetProfile`, `DataPreview`):** The engine inspects columns, counts missing values and duplicates, computes numeric stats, and exposes a safe preview slice (`profiled`).
3. **Issues & Quality (`QualityScore`, `Issue`):** Rule checks score the dataset across four dimensions and list concrete problems with up to 5 examples (`issues_detected`).
4. **Operations (`Operation`, `OperationPreview`):** Each issue can propose a cleaning operation. Before anything changes, the user can preview up to 20 before/after rows.
5. **Approve / Reject (`Operation`):** A human explicitly approves or rejects each proposed operation (`cleaning`).
6. **Apply (`ApplyResult`):** Approved operations run in order and return row counts and before/after quality scores.
7. **Validate (`QualityScore`):** Quality checks run again on the cleaned dataset (`validated`).
8. **Export & Audit (`AuditLog`):** Users export the cleaned file, quality report, or tamper-evident hash-chained audit log (`exported`).
9. **Save Recipe & Re-run (`Recipe`, `RecipeRunResult`):** Approved operation steps (parameters only, no row data) can be saved as a reusable recipe and run against next month's file, flagging any schema drift (`DriftReport`) for human review.

---

## 2. What Each Data Object Means

| Object | File | Plain-English Meaning |
| --- | --- | --- |
| `SessionStatus`, `Severity`, `IssueType`, `OperationType`, `OperationStatus`, `DriftType` | `common.py` | Fixed string enums shared across the API so every module uses the exact same status and category names. |
| `ErrorResponse` | `common.py` | Standard error JSON (`code`, `message`, optional `details`) returned for 404s and other errors. |
| `SessionInfo` | `dataset.py` | Metadata card for one uploaded file (ID, filename, status, row/column counts, timestamp, plus optional upload warnings, `sheet_names`, `encoding`, `delimiter`, and `file_size_bytes`). |
| `ColumnProfile` | `dataset.py` | Summary of one column: inferred type, missing count/%, unique count, up to 5 samples, and optional numeric stats (`min`, `max`, `mean`, `median`). |
| `DatasetProfile` | `dataset.py` | Full dataset profile: row/column counts, duplicate row count, and the list of `ColumnProfile` objects. |
| `DataPreview` | `dataset.py` | Columns plus a small slice of rows for rendering a preview table in the UI. |
| `QualityDimension` | `quality.py` | Score (0–100) for one dimension (`completeness`, `validity`, `uniqueness`, `consistency`). If `assessed` is `false`, `score` **must** be `null` (never a fake 100). |
| `QualityScore` | `quality.py` | All four `QualityDimension` results, a `composite` score (`null` if nothing was assessed), and a plain-English `formula_description`. |
| `Issue` | `issue.py` | One detected problem with a stable ID, severity, affected row count, up to 5 `{row_index, value}` examples, optional suggested operation, and rationale. |
| `Operation` | `operation.py` | One cleaning step (type, target columns, `params` dict, rationale, approval status, affected count). |
| `OperationPreview` | `operation.py` | Side-by-side `before` and `after` sample row dicts (max 20 rows) for a single operation. |
| `ApplyResult` | `operation.py` | Outcome of applying approved operations: applied IDs, rows before/after, and quality before/after. |
| `DriftItem` | `drift.py` | One schema or format mismatch (e.g. `column_renamed`) between a saved recipe and a new file. |
| `DriftReport` | `drift.py` | Boolean `has_drift` flag plus the list of `DriftItem` records. |
| `Recipe` | `recipe.py` | Reusable pipeline saved from a session: ordered `operations` (params only, zero row data) and `expected_columns`. |
| `RecipeRunResult` | `recipe.py` | Outcome of running a recipe on a new file: `new_session_id`, `drift` report, and `needs_review` checklist for a human. |
| `AuditEntry` | `audit.py` | Single tamper-evident audit event with `prev_hash` (`"GENESIS"` for the first entry) and SHA-256 `entry_hash`. |
| `AuditLog` | `audit.py` | Chronological list of `AuditEntry` objects for a session plus `chain_valid` (`True` only if every hash link checks out). |
| `AIContext` | `ai.py` | Transparency log of what summary metadata was sent to the AI. `contains_raw_rows` is **always** `false`. |
| `AIExplanation` | `ai.py` | Plain-English explanation and recommendation for an issue, backed by engine-supplied `grounded_facts`. `ai_generated=false` means fallback template text. |

---

## 3. Endpoint Ownership & Mock Behavior

In Phase 2, all routes below are served by `backend/app/routers/mock_contract.py` using the banking transaction examples in `docs/examples/*.json`. Every mock response includes the header `X-Quantaura-Mock: true` and every OpenAPI route description starts with `MOCK:`.

- **Member 1:** owns real `sessions`, `upload`, and `export`
- **Member 2:** owns real `profile`, `quality`, `issues`, and `drift`
- **Member 3:** owns real `operations`, `apply`, `validate`, and `recipes`
- **Member 4:** owns real `AI` and `audit`
- **Members 5 & 6:** consume all endpoints from the frontend / integration layer

| Method & Path | Response Model | Owner | Notes |
| --- | --- | --- | --- |
| `GET /api/health` | `dict` | Backend Lead | **Real:** SQLite health check (`SELECT 1`). |
| `GET /api/engine-status` | `dict[str, str]` | Backend Lead | **Real:** Reports `"real"` or `"placeholder"` for profiling, cleaning, and AI engines. |
| `POST /api/sessions` | `SessionInfo` | Member 1 | **Real:** Upload `.csv`/`.xlsx` file, save read-only original snapshot, and create session. |
| `GET /api/sessions` | `list[SessionInfo]` | Member 1 | **Real:** List all uploaded sessions, newest first. |
| `GET /api/sessions/{id}` | `SessionInfo` | Member 1 | **Real:** Fetch session metadata (`404 ErrorResponse` if missing). |
| `DELETE /api/sessions/{id}` | `dict` | Member 1 | **Real:** Delete a session and its stored files on disk. |
| `GET /api/sessions/{id}/preview?limit=&sheet=` | `DataPreview` | Member 1 | **Real:** Up to `limit` (default 50, max 500) original rows (`null` for missing cells). |
| `GET /api/sessions/{id}/profile` | `DatasetProfile` | Member 2 | **Workflow (pluggable):** Runs `ProfilingEngine`, caches result, sets status `profiled`. |
| `GET /api/sessions/{id}/quality` | `QualityScore` | Member 2 | **Workflow (pluggable):** Runs `ProfilingEngine`, saves initial `'before'` snapshot. |
| `GET /api/sessions/{id}/issues` | `list[Issue]` | Member 2 | **Workflow (pluggable):** Runs `ProfilingEngine` + `CleaningEngine.propose_operations`. |
| `GET /api/sessions/{id}/issues/{issue_id}/explanation` | `AIExplanation` | Member 4 | **Mock:** Grounded issue explanation (or deterministic fallback). |
| `GET /api/sessions/{id}/operations` | `list[Operation]` | Member 3 | **Workflow:** Lists stored operations in position order. |
| `POST /api/sessions/{id}/operations/{op_id}/preview` | `OperationPreview` | Member 3 | **Workflow (pluggable):** Up to 20 before/after sample rows for one operation. |
| `POST /api/sessions/{id}/operations/{op_id}/approve` | `Operation` | Member 3 | **Workflow:** Marks a proposed operation `approved`. |
| `POST /api/sessions/{id}/operations/{op_id}/reject` | `Operation` | Member 3 | **Workflow:** Marks a proposed operation `rejected`. |
| `POST /api/sessions/{id}/apply` | `ApplyResult` | Member 3 | **Workflow (pluggable):** Applies only approved operations to a copy and saves `cleaned.csv`. |
| `POST /api/sessions/{id}/validate` | `QualityScore` | Member 3 | **Workflow (pluggable):** Re-runs detection & quality on `cleaned.csv`, saves `'after'` snapshot. |
| `GET /api/sessions/{id}/audit` | `AuditLog` | Member 4 | **Real:** Hash-chained audit log loaded from SQLite and verified by `verify_chain`. |
| `GET /api/sessions/{id}/export?kind=cleaned\|report\|audit` | `dict` | Member 1 | **Mock:** Export cleaned dataset, quality report, or audit log. |
| `GET /api/ai/context/{session_id}` | `AIContext` | Member 4 | **Mock:** Shows exact metadata sent to AI (`contains_raw_rows=false`). |
| `POST /api/recipes` | `Recipe` | Member 3 | **Mock:** Save approved operations as a reusable recipe. |
| `GET /api/recipes` | `list[Recipe]` | Member 3 | **Mock:** List saved recipes. |
| `POST /api/recipes/{id}/run` | `RecipeRunResult` | Member 3 + Member 2 | **Mock:** Upload new file against recipe; Member 2 supplies `DriftReport`. |

---

## 4. Mock Test IDs (Phase 2)

When testing the Phase 2 mock endpoints in `/docs` or automated tests, use the IDs from `docs/examples/`:

- Session ID: `sess_tx_jan2026`
- Issue ID: `iss_mixed_dates_transaction_date`
- Operation ID: `op_std_dates_01`
- Recipe ID: `rec_monthly_bank_v1`

Any unknown ID returns HTTP `404` with an `ErrorResponse` body.

---

## 5. How to Plug In Your Engine

The workflow router (`backend/app/routers/workflows.py`) discovers each team member's engine automatically through `backend/app/services/engine_registry.py`. Until your file exists, the backend runs a clearly labeled placeholder and sets `X-Quantaura-Placeholder: true` on engine responses.

### Where to Put Your Code & Required Methods

| Owner | File to Create | Class Name | Exact Methods (`backend/app/services/interfaces.py`) |
| --- | --- | --- | --- |
| **Member 2** | `backend/app/services/profiling.py` | `RealProfilingEngine` | `profile_dataset(df, session_id) -> DatasetProfile`<br>`detect_issues(df, session_id) -> list[Issue]`<br>`compute_quality(df, issues, session_id) -> QualityScore`<br>`detect_drift(df, recipe) -> DriftReport` |
| **Member 3** | `backend/app/services/cleaning.py` | `RealCleaningEngine` | `propose_operations(df, issues) -> list[Operation]`<br>`preview_operation(df, operation) -> OperationPreview`<br>`apply_operations(df, operations) -> pandas.DataFrame` |
| **Member 4** | `backend/app/services/ai_engine.py` | `RealAIEngine` | `explain_issue(issue, facts) -> AIExplanation`<br>`build_context(session_id, issue) -> AIContext` |

### Rules Every Engine Must Follow

1. **Original DataFrame is always all-text:** The `df` passed to your engine comes from `load_original_dataframe`, where every non-empty cell is a Python `str` and only empty cells are missing (`NaN`/`None`). Convert strings to numbers or dates **inside your own functions** on temporary Series/copies — never assume `df` already has numeric or datetime dtypes.
2. **Never mutate `df` in place:** `ProfilingEngine` is strictly read-only. `CleaningEngine` must always work on `df.copy(deep=True)` and return a new DataFrame.
3. **Deterministic cleaning only:** `CleaningEngine` must apply `operations` in the exact order given, with no AI code execution.
4. **No raw rows to AI:** `AIEngine` must never receive raw rows (`contains_raw_rows=False`), must cite only numbers supplied in `facts`, and must fall back to deterministic template text (`ai_generated=False`) when AI is disabled.

### How to Test Locally & Confirm Connection

1. Test your class directly in Python using `tiny_transactions.csv`:
   ```python
   import pandas as pd
   from app.services.profiling import RealProfilingEngine

   df = pd.read_csv("../data/samples/tiny_transactions.csv", dtype=str, keep_default_na=False, na_values=[""])
   engine = RealProfilingEngine()
   print(engine.profile_dataset(df, "sess_local_test"))
   ```
2. Start the server (`uvicorn app.main:app --reload --port 8000` from `backend/`) and call **`GET /api/engine-status`**:
   - `"placeholder"` means your file/class is not created yet.
   - `"real"` means `engine_registry.py` imported your class and verified every required method.
   - If a required method is missing, the registry raises a clear error naming the missing method.

---

## 6. Changelog

- **2026-12-05 (Phase 4A):** Added engine `Protocol` contracts (`services/interfaces.py`), labeled placeholder engines (`services/placeholders.py`), automatic registry + `GET /api/engine-status` (`services/engine_registry.py`), SQLite workflow tables + migrations (`db.py`, `services/store.py`), transaction-safe SHA-256 audit store (`services/audit_store.py`), and real workflow endpoints (`routers/workflows.py`). Replaced the 10 corresponding workflow mocks in `mock_contract.py` (leaving export, recipes, AI context, and AI explanation as mocks).
- **2026-12-05 (Phase 3):** Added optional fields to `SessionInfo` (`warnings`, `sheet_names`, `encoding`, `delimiter`, `file_size_bytes`) — additive only, all existing fields unchanged. Replaced the mock versions of `POST /api/sessions`, `GET /api/sessions/{id}`, and `GET /api/sessions/{id}/preview` with real implementations in `backend/app/routers/sessions.py`, and added `GET /api/sessions` and `DELETE /api/sessions/{id}`.
