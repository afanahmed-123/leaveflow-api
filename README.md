# LeaveFlow

A small Leave Management API built with FastAPI, Pydantic v2, SQLAlchemy, and SQLite.

Employees request leave, managers approve or reject it, and HR maintains employees, leave
types, and the holiday calendar. Working days exclude weekends and configured holidays, and
balances can never go negative.

## Status

Steps 0-2 are complete: project scaffolding, the pure domain rules, and the persistence
layer with reference-data endpoints and seed data. Steps 3-5 (leave request submission,
approval, cancellation) are next.

## Quickstart

```powershell
# Use the project virtual environment (dependencies are installed there)
.venv\Scripts\python.exe -m pip install -r requirements.txt

# Run the API
.venv\Scripts\python.exe -m uvicorn app.main:app --reload

# Populate demo data (safe to re-run)
.venv\Scripts\python.exe seed.py

# Run the test suite
.venv\Scripts\python.exe -m pytest -v
```

The API starts on `http://127.0.0.1:8000`. `GET /health` reports API and database
readiness. Interactive docs are at `/docs`.

### Identity

Until real authentication lands, every request identifies the caller with an
`X-User-Id` header naming a seeded employee. Missing, malformed, unknown, or inactive
identities get `401`; an authenticated caller without the required role gets `403`.

`seed.py` creates: 1 and 2 as employees, 3 as a manager, 4 as HR, 5 as an inactive
employee. For example:

```powershell
curl.exe -H "X-User-Id: 4" http://127.0.0.1:8000/employees
```

### Reference-data endpoints

| Method | Path | Access |
| --- | --- | --- |
| `POST` / `GET` | `/employees` | HR writes; HR and managers read |
| `GET` | `/employees/{id}` | Self, HR, or a manager |
| `POST` / `GET` | `/leave-types` | HR writes; any active employee reads |
| `POST` / `GET` | `/holidays`, `DELETE /holidays/{id}` | HR writes; any active employee reads |
| `GET` | `/leave-balances?employee_id=&year=` | Self, HR, or a manager |

Reading balances provisions any missing rows for that employee, leave type, and year,
snapshotting `entitled_days` from the leave type at that moment. Editing a leave type
later does not rewrite existing balances.

Configuration is read from the environment:

| Variable | Default |
| --- | --- |
| `LEAVEFLOW_DATABASE_URL` | `sqlite:///<project root>/leaveflow.db` |

## Project layout

```
app/
  main.py              FastAPI application factory, lifespan, router wiring
  config.py            Environment-backed settings
  db.py                Engine, session factory, SQLite pragmas, request transaction
  models.py            ORM models plus CHECK/UNIQUE constraints and indexes
  errors.py            Domain error hierarchy mapped to HTTP status codes
  domain/              Pure business rules (no database, no HTTP)
    working_days.py    Weekend/holiday-aware working-day counting
    rules.py           Date validation, overlap, status transitions, authorization
  schemas/             Pydantic request/response models and field validation
  services/            Transactional operations (employees, leave types, holidays, balances)
  api/
    deps.py            X-User-Id identity resolution and role gates
    errors.py          Domain error -> JSON error envelope
    routers/           health, employees, leave_types, holidays, balances
seed.py                Idempotent demo data
tests/
  unit/                Pure rules, model constraints, config, seed tests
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

## Database safety nets

Constraints in the schema mirror the application rules, so no code path can persist
invalid data: `end_date >= start_date`, `working_days > 0`, known statuses and roles,
`0 <= used_days <= entitled_days`, one balance row per employee/type/year, unique
case-insensitive employee emails and leave type names, and one row per holiday date.

## Roadmap

- **Step 3:** submit and query leave requests with pagination and filters.
- **Step 4:** transactional approval/rejection with concurrency protection.
- **Step 5:** cancellation, refunds, and end-to-end hardening.
