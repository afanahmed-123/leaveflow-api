"""Employees, leave types, and holidays: creation, duplicates, validation."""

from __future__ import annotations

import pytest

from tests.conftest import auth


# --- Employees -------------------------------------------------------------


def test_hr_creates_employee(seeded_client, seed_data):
    response = seeded_client.post(
        "/employees",
        json={"full_name": "  Nadia Farouk ", "email": " Nadia@Test.Local "},
        headers=auth(seed_data.hr),
    )
    assert response.status_code == 201
    body = response.json()
    assert body["full_name"] == "Nadia Farouk"  # trimmed
    assert body["email"] == "Nadia@Test.Local"
    assert body["role"] == "employee"
    assert body["is_active"] is True
    assert body["id"] > 0


def test_hr_creates_manager_with_manager_link(seeded_client, seed_data):
    response = seeded_client.post(
        "/employees",
        json={
            "full_name": "Sam Lee",
            "email": "sam@test.local",
            "role": "manager",
            "manager_id": seed_data.hr.id,
        },
        headers=auth(seed_data.hr),
    )
    assert response.status_code == 201
    assert response.json()["role"] == "manager"
    assert response.json()["manager_id"] == seed_data.hr.id


@pytest.mark.parametrize("email", ["EMPLOYEE@test.local", "employee@TEST.local"])
def test_duplicate_email_is_case_insensitive_409(seeded_client, seed_data, email):
    response = seeded_client.post(
        "/employees",
        json={"full_name": "Copy Cat", "email": email},
        headers=auth(seed_data.hr),
    )
    assert response.status_code == 409
    assert "already exists" in response.json()["error"]["message"]


def test_unknown_manager_is_400(seeded_client, seed_data):
    response = seeded_client.post(
        "/employees",
        json={"full_name": "No Boss", "email": "noboss@test.local", "manager_id": 999},
        headers=auth(seed_data.hr),
    )
    assert response.status_code == 400


@pytest.mark.parametrize(
    "payload",
    [
        {"full_name": "A", "email": "not-an-email"},
        {"full_name": "A", "email": "missing@tld"},
        {"full_name": "", "email": "blank@test.local"},
        {"full_name": "   ", "email": "spaces@test.local"},
        {"full_name": "A", "email": "a@test.local", "role": "admin"},
        {"full_name": "A", "email": "a@test.local", "is_active": False},
        {"full_name": "A", "email": "a@test.local", "manager_id": 0},
        {"email": "a@test.local"},
    ],
)
def test_employee_validation_errors_are_422(seeded_client, seed_data, payload):
    response = seeded_client.post(
        "/employees", json=payload, headers=auth(seed_data.hr)
    )
    assert response.status_code == 422


def test_employee_list_is_paginated(seeded_client, seed_data):
    response = seeded_client.get(
        "/employees?page=1&page_size=2", headers=auth(seed_data.hr)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["page"] == 1
    assert body["page_size"] == 2
    assert body["total"] == 5
    assert len(body["items"]) == 2


def test_employee_list_page_bounds(seeded_client, seed_data):
    assert (
        seeded_client.get("/employees?page=0", headers=auth(seed_data.hr)).status_code
        == 422
    )
    assert (
        seeded_client.get(
            "/employees?page_size=101", headers=auth(seed_data.hr)
        ).status_code
        == 422
    )


def test_get_unknown_employee_is_404(seeded_client, seed_data):
    response = seeded_client.get("/employees/9999", headers=auth(seed_data.hr))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


# --- Leave types -----------------------------------------------------------


def test_hr_creates_leave_type(seeded_client, seed_data):
    response = seeded_client.post(
        "/leave-types",
        json={"name": "Parental", "yearly_allowance": 90},
        headers=auth(seed_data.hr),
    )
    assert response.status_code == 201
    assert response.json()["yearly_allowance"] == 90


def test_zero_allowance_is_allowed(seeded_client, seed_data):
    response = seeded_client.post(
        "/leave-types",
        json={"name": "Unpaid", "yearly_allowance": 0},
        headers=auth(seed_data.hr),
    )
    assert response.status_code == 201


def test_duplicate_leave_type_is_case_insensitive_409(seeded_client, seed_data):
    response = seeded_client.post(
        "/leave-types",
        json={"name": "annual", "yearly_allowance": 5},
        headers=auth(seed_data.hr),
    )
    assert response.status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "Negative", "yearly_allowance": -1},
        {"name": "Too Many", "yearly_allowance": 367},
        {"name": "", "yearly_allowance": 1},
        {"name": "Missing", },
        {"name": "Float", "yearly_allowance": 1.5},
        {"name": "Extra", "yearly_allowance": 1, "unexpected": True},
    ],
)
def test_leave_type_validation_errors_are_422(seeded_client, seed_data, payload):
    response = seeded_client.post(
        "/leave-types", json=payload, headers=auth(seed_data.hr)
    )
    assert response.status_code == 422


def test_any_employee_can_read_leave_types(seeded_client, seed_data):
    response = seeded_client.get("/leave-types", headers=auth(seed_data.employee))
    assert response.status_code == 200
    assert response.json()["total"] == 2


# --- Holidays --------------------------------------------------------------


def test_hr_creates_holiday(seeded_client, seed_data):
    response = seeded_client.post(
        "/holidays",
        json={"holiday_date": "2026-12-25", "name": "Christmas Day"},
        headers=auth(seed_data.hr),
    )
    assert response.status_code == 201
    assert response.json()["holiday_date"] == "2026-12-25"


def test_duplicate_holiday_date_is_409(seeded_client, seed_data):
    payload = {"holiday_date": "2026-12-25", "name": "Christmas"}
    first = seeded_client.post("/holidays", json=payload, headers=auth(seed_data.hr))
    second = seeded_client.post("/holidays", json=payload, headers=auth(seed_data.hr))
    assert first.status_code == 201
    assert second.status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"holiday_date": "not-a-date", "name": "X"},
        {"holiday_date": "2026-13-01", "name": "X"},
        {"holiday_date": "2026-01-01", "name": ""},
        {"name": "No Date"},
    ],
)
def test_holiday_validation_errors_are_422(seeded_client, seed_data, payload):
    response = seeded_client.post(
        "/holidays", json=payload, headers=auth(seed_data.hr)
    )
    assert response.status_code == 422


def test_holiday_list_filters_by_year_and_range(seeded_client, seed_data):
    for day, name in [
        ("2026-01-01", "New Year"),
        ("2026-07-04", "Independence"),
        ("2027-01-01", "Next Year"),
    ]:
        seeded_client.post(
            "/holidays",
            json={"holiday_date": day, "name": name},
            headers=auth(seed_data.hr),
        )

    by_year = seeded_client.get("/holidays?year=2026", headers=auth(seed_data.employee))
    assert by_year.json()["total"] == 2

    by_range = seeded_client.get(
        "/holidays?start=2026-06-01&end=2026-12-31", headers=auth(seed_data.employee)
    )
    assert by_range.json()["total"] == 1

    ordered = seeded_client.get("/holidays?year=2026", headers=auth(seed_data.employee))
    dates = [item["holiday_date"] for item in ordered.json()["items"]]
    assert dates == sorted(dates)


def test_hr_deletes_holiday(seeded_client, seed_data):
    created = seeded_client.post(
        "/holidays",
        json={"holiday_date": "2026-08-01", "name": "Civic Holiday"},
        headers=auth(seed_data.hr),
    )
    holiday_id = created.json()["id"]

    deleted = seeded_client.delete(
        f"/holidays/{holiday_id}", headers=auth(seed_data.hr)
    )
    assert deleted.status_code == 204
    assert deleted.content == b""

    remaining = seeded_client.get("/holidays?year=2026", headers=auth(seed_data.employee))
    assert remaining.json()["total"] == 0


def test_deleting_unknown_holiday_is_404(seeded_client, seed_data):
    response = seeded_client.delete("/holidays/9999", headers=auth(seed_data.hr))
    assert response.status_code == 404


def test_timestamps_are_serialized_as_utc(seeded_client, seed_data):
    body = seeded_client.get("/leave-types", headers=auth(seed_data.employee)).json()
    created_at = body["items"][0]["created_at"]
    # SQLite returns naive datetimes; the API must mark them UTC instead of
    # letting clients misinterpret them as local time.
    assert created_at.endswith("Z") or created_at.endswith("+00:00")


def test_error_envelope_shape_on_conflict(seeded_client, seed_data):
    payload = {"holiday_date": "2026-12-25", "name": "Christmas"}
    seeded_client.post("/holidays", json=payload, headers=auth(seed_data.hr))
    response = seeded_client.post("/holidays", json=payload, headers=auth(seed_data.hr))
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == "CONFLICT"
