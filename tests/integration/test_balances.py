"""Balance provisioning, snapshotting, authorization, and error cases.

These tests drive the endpoints, plus a direct-service test for the
concurrent-creation retry path that is hard to trigger deterministically over
HTTP.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from app.services import balances as service
from tests.conftest import auth


def test_employee_reads_own_balances_and_rows_are_provisioned(
    seeded_client, seed_data, session_factory
):
    response = seeded_client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}&year=2026",
        headers=auth(seed_data.employee),
    )
    assert response.status_code == 200
    items = response.json()
    assert {item["leave_type_id"] for item in items} == {seed_data.annual, seed_data.sick}

    by_type = {item["leave_type_id"]: item for item in items}
    assert by_type[seed_data.annual]["entitled_days"] == 20
    assert by_type[seed_data.annual]["used_days"] == 0
    assert by_type[seed_data.annual]["remaining_days"] == 20
    assert by_type[seed_data.sick]["entitled_days"] == 10


def test_provisioning_is_idempotent(seeded_client, seed_data):
    first = seeded_client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}&year=2026",
        headers=auth(seed_data.employee),
    ).json()
    second = seeded_client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}&year=2026",
        headers=auth(seed_data.employee),
    ).json()
    assert first == second


def test_entitlement_is_snapshotted_then_stable(
    seeded_client, seed_data
):
    seeded_client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}&year=2026",
        headers=auth(seed_data.employee),
    )
    # Editing the leave type does not rewrite the already-created balance row
    # (there is no update endpoint yet, so this is asserted through the service
    # boundary in the unit test below). Here we prove a second read is stable.
    again = seeded_client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}&year=2026",
        headers=auth(seed_data.employee),
    ).json()
    assert {item["entitled_days"] for item in again} == {20, 10}


@pytest.mark.parametrize("actor_name", ["manager", "hr"])
def test_manager_and_hr_can_read_anyones_balances(
    seeded_client, seed_data, actor_name
):
    actor = getattr(seed_data, actor_name)
    response = seeded_client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}&year=2026",
        headers=auth(actor),
    )
    assert response.status_code == 200


def test_employee_cannot_read_someone_elses_balances(seeded_client, seed_data):
    response = seeded_client.get(
        f"/leave-balances?employee_id={seed_data.other_employee.id}&year=2026",
        headers=auth(seed_data.employee),
    )
    assert response.status_code == 403


def test_balances_for_unknown_employee_are_404(seeded_client, seed_data):
    response = seeded_client.get(
        "/leave-balances?employee_id=9999&year=2026", headers=auth(seed_data.hr)
    )
    assert response.status_code == 404


def test_year_defaults_to_current_year(seeded_client, seed_data):
    response = seeded_client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}",
        headers=auth(seed_data.employee),
    )
    assert response.status_code == 200
    assert response.json()  # provisioned for today's year


@pytest.mark.parametrize(
    "query",
    ["employee_id=0", "employee_id=abc", "year=1969", "leave_type_id=abc"],
)
def test_balance_query_validation_is_422(seeded_client, seed_data, query):
    response = seeded_client.get(
        f"/leave-balances?{query}", headers=auth(seed_data.employee)
    )
    assert response.status_code == 422


def test_filtering_by_leave_type_provisions_only_that_type(seeded_client, seed_data):
    response = seeded_client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}"
        f"&year=2026&leave_type_id={seed_data.sick}",
        headers=auth(seed_data.employee),
    )
    assert response.status_code == 200
    assert [item["leave_type_id"] for item in response.json()] == [seed_data.sick]


def test_inactive_leave_types_are_not_provisioned_by_default(
    seeded_client, seed_data, session_factory
):
    from app.models import LeaveType

    with session_factory() as session:
        retired = LeaveType(name="Retired", yearly_allowance=5, is_active=False)
        session.add(retired)
        session.commit()
        retired_id = retired.id

    response = seeded_client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}&year=2026",
        headers=auth(seed_data.employee),
    )
    assert retired_id not in {item["leave_type_id"] for item in response.json()}


# --- Service-level: snapshot stability and concurrent creation -------------


def test_entitled_days_do_not_change_when_leave_type_changes(
    engine, session_factory, seed_data
):
    from app.models import LeaveType

    with session_factory() as session:
        before = service.get_or_create_balance(
            session, seed_data.employee.id, seed_data.annual, 2026
        )
        session.commit()
        assert before.entitled_days == 20

        leave_type = session.get(LeaveType, seed_data.annual)
        leave_type.yearly_allowance = 30
        session.commit()

        after = service.get_or_create_balance(
            session, seed_data.employee.id, seed_data.annual, 2026
        )
        session.commit()
        assert after.entitled_days == 20


def test_creation_retry_returns_the_winning_row(
    engine, session_factory, seed_data, monkeypatch
):
    """Force the "row appeared after our check" race deterministically.

    SQLite's BEGIN IMMEDIATE serializes real writers, so the retry branch is
    otherwise unreachable in tests. Making the first lookup miss simulates a
    competitor that committed between our check and our insert.
    """
    from app.services import balances as service_module

    real_get_balance = service_module.get_balance
    calls = {"count": 0}

    def first_lookup_misses(db, employee_id, leave_type_id, year):
        calls["count"] += 1
        if calls["count"] == 1:
            return None
        return real_get_balance(db, employee_id, leave_type_id, year)

    monkeypatch.setattr(service_module, "get_balance", first_lookup_misses)

    with session_factory() as competitor:
        winner = service.get_or_create_balance(
            competitor, seed_data.employee.id, seed_data.sick, 2031
        )
        competitor.commit()
        winner_id = winner.id

    with session_factory() as session:
        result = service.get_or_create_balance(
            session, seed_data.employee.id, seed_data.sick, 2031
        )
        session.commit()  # must not re-raise the failed insert
        assert result.id == winner_id

    from sqlalchemy import func, select

    from app.models import LeaveBalance

    with session_factory() as session:
        count = session.execute(
            select(func.count())
            .select_from(LeaveBalance)
            .where(LeaveBalance.employee_id == seed_data.employee.id)
        ).scalar_one()
    assert count == 1


def test_concurrent_creation_produces_exactly_one_row(engine, session_factory, seed_data):
    def create() -> int:
        with session_factory() as session:
            balance = service.get_or_create_balance(
                session, seed_data.employee.id, seed_data.annual, 2030
            )
            session.commit()
            return balance.id

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(lambda _: create(), range(4)))

    assert len(set(ids)) == 1
    with session_factory() as session:
        from sqlalchemy import func, select

        from app.models import LeaveBalance

        count = session.execute(
            select(func.count())
            .select_from(LeaveBalance)
            .where(LeaveBalance.employee_id == seed_data.employee.id)
        ).scalar_one()
    assert count == 1
