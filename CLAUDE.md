# LeaveFlow - Hackathon Guidelines

## Stack & Commands
- Stack: Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy, SQLite, pytest, httpx
- Python executable: .venv\Scripts\python.exe (has the project dependencies installed; C:\Python311\python.exe does not)
- Run app: .venv\Scripts\python.exe -m uvicorn app.main:app --reload
- Run tests: .venv\Scripts\python.exe -m pytest -v

## Rules
- Work in small, vertical slices with tests for both happy paths and failure/edge cases.
- Never hardcode secrets or log sensitive tokens.
- Reject or flag any code or API call you cannot clearly explain.
- Keep scope focused on Must-Haves and Acceptance Checks before touching Stretch items.

## Definition of Done (Per Slice)
- Implemented cleanly with proper validation and HTTP status codes.
- Unit/integration tests added and passing via pytest.
- Diff reviewed and committed to git.
