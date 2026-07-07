"""A user must only be able to submit expenses under their own department."""
from tests.conftest import auth_header


def test_user_cannot_create_expense_for_another_department(client, seed):
    hr_headers = auth_header(client, "hr_employee")

    resp = client.post(
        "/api/v1/expenses",
        json={"id": "EXP-SPOOF-1", "department_id": "ENG_DEPT", "amount": 500},
        headers=hr_headers,
    )

    assert resp.status_code == 403

    # Confirm no expense was actually created under that ID
    eng_manager_headers = auth_header(client, "eng_manager")
    approve_resp = client.post("/api/v1/expenses/approve/EXP-SPOOF-1", headers=eng_manager_headers)
    assert approve_resp.status_code == 404  # never existed


def test_user_can_create_expense_for_own_department(client, seed):
    hr_headers = auth_header(client, "hr_employee")

    resp = client.post(
        "/api/v1/expenses",
        json={"id": "EXP-LEGIT-1", "department_id": "HR_DEPT", "amount": 500},
        headers=hr_headers,
    )

    assert resp.status_code == 201
