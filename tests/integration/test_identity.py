"""Identity resolution and role gates.

Every protected endpoint must answer 401 for a missing/unknown/inactive
identity and 403 for an authenticated caller without the required role. These
are the guards the whole permission model rests on.
"""

from __future__ import annotations

import pytest

from tests.conftest import auth

PROTECTED_REQUESTS = [
    ("get", "/employees", None),
    ("get", "/employees/1", None),
    ("get", "/leave-types", None),
    ("get", "/holidays", None),
    ("get", "/leave-balances?employee_id=1", None),
    ("post", "/employees", {"full_name": "X", "email": "x@test.local"}),
    ("post", "/leave-types", {"name": "X", "yearly_allowance": 1}),
    ("post", "/holidays", {"holiday_date": "2026-01-01", "name": "X"}),
    ("delete", "/holidays/1", None),
]


def _call(client, method: str, path: str, json_body, headers):
    if json_body is None:
        return getattr(client, method)(path, headers=headers)
    return getattr(client, method)(path, json=json_body, headers=headers)


@pytest.mark.parametrize(("method", "path", "body"), PROTECTED_REQUESTS)
def test_missing_identity_is_401(seeded_client, method, path, body):
    response = _call(seeded_client, method, path, body, headers={})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"
    assert response.headers["WWW-Authenticate"] == "X-User-Id"


@pytest.mark.parametrize("raw_id", ["abc", "1.5", "", "  ", "-1"])
def test_malformed_identity_is_401(seeded_client, raw_id):
    response = seeded_client.get("/leave-types", headers={"X-User-Id": raw_id})
    assert response.status_code == 401


def test_unknown_employee_is_401(seeded_client):
    response = seeded_client.get("/leave-types", headers={"X-User-Id": "99999"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_inactive_employee_is_401(seeded_client, seed_data):
    response = seeded_client.get("/leave-types", headers=auth(seed_data.inactive))
    assert response.status_code == 401


def test_unknown_and_inactive_share_the_same_message(seeded_client, seed_data):
    unknown = seeded_client.get("/leave-types", headers={"X-User-Id": "99999"}).json()
    inactive = seeded_client.get(
        "/leave-types", headers=auth(seed_data.inactive)
    ).json()
    assert unknown == inactive


# --- Role gates on writes --------------------------------------------------


@pytest.mark.parametrize("actor_name", ["employee", "manager"])
def test_non_hr_cannot_create_employees(seeded_client, seed_data, actor_name):
    actor = getattr(seed_data, actor_name)
    response = seeded_client.post(
        "/employees",
        json={"full_name": "New Person", "email": "new@test.local"},
        headers=auth(actor),
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.parametrize("actor_name", ["employee", "manager"])
def test_non_hr_cannot_create_leave_types(seeded_client, seed_data, actor_name):
    actor = getattr(seed_data, actor_name)
    response = seeded_client.post(
        "/leave-types",
        json={"name": "Bonus", "yearly_allowance": 3},
        headers=auth(actor),
    )
    assert response.status_code == 403


@pytest.mark.parametrize("actor_name", ["employee", "manager"])
def test_non_hr_cannot_create_or_delete_holidays(seeded_client, seed_data, actor_name):
    actor = getattr(seed_data, actor_name)
    created = seeded_client.post(
        "/holidays",
        json={"holiday_date": "2026-05-01", "name": "Labour Day"},
        headers=auth(actor),
    )
    deleted = seeded_client.delete("/holidays/1", headers=auth(actor))
    assert created.status_code == 403
    assert deleted.status_code == 403


# --- Role gates on reads ---------------------------------------------------


def test_employee_cannot_list_employees(seeded_client, seed_data):
    response = seeded_client.get("/employees", headers=auth(seed_data.employee))
    assert response.status_code == 403


@pytest.mark.parametrize("actor_name", ["manager", "hr"])
def test_manager_and_hr_can_list_employees(seeded_client, seed_data, actor_name):
    actor = getattr(seed_data, actor_name)
    assert seeded_client.get("/employees", headers=auth(actor)).status_code == 200


def test_employee_can_read_own_record(seeded_client, seed_data):
    response = seeded_client.get(
        f"/employees/{seed_data.employee.id}", headers=auth(seed_data.employee)
    )
    assert response.status_code == 200
    assert response.json()["email"] == seed_data.employee.email


def test_employee_cannot_read_another_record(seeded_client, seed_data):
    response = seeded_client.get(
        f"/employees/{seed_data.other_employee.id}", headers=auth(seed_data.employee)
    )
    assert response.status_code == 403


def test_manager_can_read_another_employee(seeded_client, seed_data):
    response = seeded_client.get(
        f"/employees/{seed_data.employee.id}", headers=auth(seed_data.manager)
    )
    assert response.status_code == 200
