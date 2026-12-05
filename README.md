# LeaveFlow

A small Leave Management API built with FastAPI, Pydantic v2, SQLAlchemy, and SQLite.

Employees request leave, managers approve or reject it, and HR maintains employees, leave
types, and the holiday calendar. Working days exclude weekends and configured holidays, and
balances can never go negative.

## Status

Steps 0 and 1 are complete: project scaffolding and the pure domain rules.
Steps 2-5 (persistence, request submission, approval, cancellation) are next.

## Quickstart

```powershell
# Use the project virtual environment (dependencies are installed there)
.venv\Scripts\python.exe -m pip install -r requirements.txt

# Run the API
.venv\Scripts\python.exe -m uvicorn app.main:app --reload

# Run the test suite
.venv\Scripts\python.exe -m pytest -v
```

The API starts on `http://127.0.0.1:8000`. `GET /health` reports API and database
readiness.

Configuration is read from the environment:

| Variable | Default |
| --- | --- |
| `LEAVEFLOW_DATABASE_URL` | `sqlite:///<project root>/leaveflow.db` |

## Project layout

```
app/
  main.py              FastAPI application factory and router wiring
  config.py            Environment-backed settings
  db.py                Engine, session factory, SQLite pragmas, request transaction
  errors.py            Domain error hierarchy mapped to HTTP status codes
  domain/              Pure business rules (no database, no HTTP)
    working_days.py    Weekend/holiday-aware working-day counting
    rules.py           Date validation, overlap, status transitions, authorization
  api/
    errors.py          Domain error -> JSON error envelope
    routers/health.py  Liveness/readiness endpoint
tests/
  unit/                Pure domain and error-mapping tests
  integration/         HTTP-level tests via FastAPI TestClient
```

Layers are separated so the tricky rules can be tested without a database or HTTP, and so
routers stay thin and services own transaction boundaries.

## Domain rules (implemented so far)

- Working days count every date from `start_date` to `end_date` inclusive, skipping
  Saturdays, Sundays, and configured holidays.
- A request must fall inside one calendar year; cross-year requests are rejected.
- Ranges overlap when they share at least one calendar day. Adjacent ranges do not overlap.
- `pending` may become `approved`, `rejected`, or `cancelled`.
- `approved` may become `cancelled`; `rejected` and `cancelled` are terminal.
- Only managers decide requests, and never their own.
- Only the requesting employee cancels, and only before the leave starts.

## Policy decisions

1. Any manager may decide any request; the schema still records direct managers for a
   future tightening.
2. HR cannot approve or reject requests.
3. Cross-year requests are rejected; employees submit one request per year.
4. Overlap is checked across all leave types.
5. Cancelling an approved future leave is allowed and refunds the deducted days.
6. Identity is a development stub (`X-User-Id`) until real authentication is added.

## Roadmap

- **Step 2:** database models and constraints, reference-data endpoints, seed data.
- **Step 3:** submit and query leave requests with pagination and filters.
- **Step 4:** transactional approval/rejection with concurrency protection.
- **Step 5:** cancellation, refunds, and end-to-end hardening.
