# LeaveFlow

A small Leave Management API built with FastAPI, Pydantic v2, SQLAlchemy, and SQLite.

Employees request leave, managers approve or reject it, and HR maintains employees, leave
types, and the holiday calendar. Working days exclude weekends and configured holidays, and
balances can never go negative.

## Status

All five steps are complete: scaffolding, pure domain rules, persistence with reference
data, submission and listing, transactional approval/rejection, and cancellation with
refunds.

### What is intentionally out of scope

Half-day leave, automatic year-end carry-over, approval delegation, and real
authentication are not implemented. Identity remains the `X-User-Id` development stub
described below.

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
| `POST` / `GET` | `/leave-requests` | Any active employee writes (for themselves) |
| `GET` | `/leave-requests/{id}` | Self, HR, or a manager |
| `POST` | `/leave-requests/{id}/approve`, `/reject` | Managers only, never their own |
| `POST` | `/leave-requests/{id}/cancel` | The requesting employee only |

Reading balances provisions any missing rows for that employee, leave type, and year,
snapshotting `entitled_days` from the leave type at that moment. Editing a leave type
later does not rewrite existing balances.

### Submitting a leave request

The requester is always the caller from `X-User-Id`; the create payload has no
`employee_id`. Submission validates, in order:

| Check | Failure |
| --- | --- |
| `end_date >= start_date` | `400 DATE_ORDER_INVALID` |
| Start and end in the same calendar year | `400 CROSS_YEAR_NOT_ALLOWED` |
| Leave type exists / is active | `404 NOT_FOUND` / `400 LEAVE_TYPE_INACTIVE` |
| Range contains working days (weekends and holidays excluded) | `400 NO_WORKING_DAYS` |
| No `pending`/`approved` overlap for that employee, any leave type | `409 OVERLAP` |
| `remaining_days >= working_days` | `409 INSUFFICIENT_BALANCE` |

`working_days` is snapshotted at submission; adding a holiday later does not change an
existing request. Balance is checked but **not** deducted until approval.

```powershell
curl.exe -X POST http://127.0.0.1:8000/leave-requests `
  -H "X-User-Id: 1" -H "Content-Type: application/json" `
  -d '{\"leave_type_id\": 1, \"start_date\": \"2026-01-05\", \"end_date\": \"2026-01-09\"}'
```

### Listing leave requests

`GET /leave-requests` supports `page`, `page_size`, `status`, `leave_type_id`,
`employee_id`, `start_date`, and `end_date` (the date filters select requests whose leave
period intersects the window). Results are newest first, with `id` breaking ties so pages
never duplicate or skip rows.

Employees see only their own requests regardless of `employee_id`. Managers and HR see all
requests and may filter by employee; the payload does not expose decision notes to
non-deciders because those fields are not yet written.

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

### Approving and rejecting

Managers (never the requester) move a `pending` request to `approved` or `rejected`.
Approval deducts the request's `working_days`; rejection changes nothing. The optional
JSON body is `{"note": "..."}`.

| Check | Failure |
| --- | --- |
| Caller is a manager and not the requester | `403 FORBIDDEN` / `SELF_APPROVAL_FORBIDDEN` |
| Request exists | `404 NOT_FOUND` |
| Request is still `pending` | `409 INVALID_TRANSITION` |
| Approval: no other **approved** leave overlaps it | `409 OVERLAP` |
| Approval: balance still covers the days | `409 INSUFFICIENT_BALANCE` |

Only *approved* rows block an approval. Pending rows are already de-duplicated at
submission, and blocking on them at approval would deadlock two overlapping pending
requests: each would refuse because of the other, so neither could ever be approved.

### Concurrency

Every request runs in one transaction that begins with SQLite `BEGIN IMMEDIATE`. Decisions
add three guards on top:

1. **Compare-and-set** — the status moves only `WHERE status = 'pending'`; a second
   decider matches zero rows and gets `409 INVALID_TRANSITION`.
2. **Overlap re-check** — an approval that appeared after submission is caught.
3. **Conditional deduction** — `UPDATE ... WHERE used_days + :n <= entitled_days`, so
   concurrent approvals cannot over-draw; a failed deduction rolls the status change back.

If a burst of writers exceeds SQLite's 5s lock wait, the database's "locked" error is
translated to `409 CONCURRENT_MODIFICATION` (retryable) rather than surfacing as a 500.
`tests/integration/test_concurrency.py` exercises these with real threads.

### Cancelling

The requesting employee (not a manager or HR, unless they are the requester) may cancel
their own `pending` or `approved` leave. The optional body is `{"note": "..."}`.

| Check | Failure |
| --- | --- |
| Caller is the requester | `403 FORBIDDEN` |
| Request exists | `404 NOT_FOUND` |
| Request is `pending` or `approved` | `409 INVALID_TRANSITION` |
| Leave has not started (`today < start_date`) | `409 INVALID_TRANSITION` |

Cancelling `pending` leave changes no balance. Cancelling `approved` leave refunds its
`working_days` in the same transaction: the status compare-and-set happens first, so of
several concurrent cancels exactly one wins and refunds, and the rest get `409`. The
refund is a conditional update (`used_days >= working_days`) so the balance can never go
negative even if data were inconsistent; a failed refund rolls the cancellation back.

## Database safety nets

Constraints in the schema mirror the application rules, so no code path can persist
invalid data: `end_date >= start_date`, `working_days > 0`, known statuses and roles,
`0 <= used_days <= entitled_days`, one balance row per employee/type/year, unique
case-insensitive employee emails and leave type names, and one row per holiday date.

## Roadmap

The MVP is complete. Natural next steps: real authentication, Alembic migrations, and
Postgres row locks to replace the global `BEGIN IMMEDIATE` write serialization.
