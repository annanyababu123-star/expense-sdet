"""Reject flow tests - same RBAC/IDOR checks as approve."""
from tests.conftest import auth_header


def test_manager_can_reject_pending_expense(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-R1", "department_id": "ENG_DEPT", "amount": 500},
                headers=eng_headers)

    manager_headers = auth_header(client, "eng_manager")
    resp = client.post("/api/v1/expenses/reject/EXP-R1", json={"reason": "duplicate submission"},
                        headers=manager_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "REJECTED"


def test_employee_cannot_reject_expenses(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-R2", "department_id": "ENG_DEPT", "amount": 500},
                headers=eng_headers)

    resp = client.post("/api/v1/expenses/reject/EXP-R2", json={"reason": "test"}, headers=eng_headers)
    assert resp.status_code == 403


def test_manager_cannot_reject_other_departments_expense(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-R3", "department_id": "ENG_DEPT", "amount": 500},
                headers=eng_headers)

    hr_manager_headers = auth_header(client, "hr_manager")
    resp = client.post("/api/v1/expenses/reject/EXP-R3", json={"reason": "test"}, headers=hr_manager_headers)
    assert resp.status_code == 403


def test_cannot_reject_an_already_approved_expense(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-R4", "department_id": "ENG_DEPT", "amount": 500},
                headers=eng_headers)
    manager_headers = auth_header(client, "eng_manager")
    client.post("/api/v1/expenses/approve/EXP-R4", headers=manager_headers)

    resp = client.post("/api/v1/expenses/reject/EXP-R4", json={"reason": "too late"}, headers=manager_headers)
    assert resp.status_code == 400


def test_rejected_expense_does_not_touch_budget(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-R5", "department_id": "ENG_DEPT", "amount": 2000},
                headers=eng_headers)
    manager_headers = auth_header(client, "eng_manager")
    client.post("/api/v1/expenses/reject/EXP-R5", json={"reason": "not a valid business expense"},
                headers=manager_headers)

    from app.database import SessionLocal
    from app.models import Budget
    db = SessionLocal()
    try:
        budget = db.query(Budget).filter(Budget.department_id == "ENG_DEPT").first()
        assert budget.remaining_budget == 5000.0  # untouched
    finally:
        db.close()
