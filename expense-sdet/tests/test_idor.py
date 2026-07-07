"""
Scenario 1: Security & Authorization Boundaries (IDOR Defense)

A manager in one department must not be able to approve an expense that
belongs to a different department just by knowing/guessing its ID.
"""
from tests.conftest import auth_header


def test_manager_cannot_approve_other_department_expense(client, seed):
    # ENG_DEPT expense created by its own employee
    eng_headers = auth_header(client, "eng_employee")
    client.post(
        "/api/v1/expenses",
        json={"id": "EXP-9921", "department_id": "ENG_DEPT", "amount": 500},
        headers=eng_headers,
    )

    # HR manager attempts to approve an ENG_DEPT expense (IDOR attempt)
    hr_manager_headers = auth_header(client, "hr_manager")
    resp = client.post("/api/v1/expenses/approve/EXP-9921", headers=hr_manager_headers)

    assert resp.status_code == 403

    # The expense must remain untouched - verify via the legitimate manager
    eng_manager_headers = auth_header(client, "eng_manager")
    get_resp = client.post("/api/v1/expenses/approve/EXP-9999-does-not-exist", headers=eng_manager_headers)
    assert get_resp.status_code == 404  # sanity check the endpoint distinguishes not-found vs forbidden

    # Confirm EXP-9921 is still PENDING by having the rightful manager approve it successfully
    approve_resp = client.post("/api/v1/expenses/approve/EXP-9921", headers=eng_manager_headers)
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "APPROVED"


def test_employee_cannot_approve_expenses_at_all(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post(
        "/api/v1/expenses",
        json={"id": "EXP-1001", "department_id": "ENG_DEPT", "amount": 200},
        headers=eng_headers,
    )

    # An EMPLOYEE role (even in the correct department) cannot approve
    resp = client.post("/api/v1/expenses/approve/EXP-1001", headers=eng_headers)
    assert resp.status_code == 403
