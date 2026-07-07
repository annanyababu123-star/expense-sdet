"""
Scenario 3: Data Integrity & Validation Fuzzing

The backend must reject malformed, malicious, or wrong-typed payloads with
a clean 4xx error - never a 500, and never allow the bad data to touch the
database.
"""
import pytest
from tests.conftest import auth_header

BAD_PAYLOADS = [
    pytest.param({"id": "EXP-BAD-1", "department_id": "ENG_DEPT", "amount": -1000}, id="negative_amount"),
    pytest.param({"id": "EXP-BAD-2", "department_id": "ENG_DEPT", "amount": "one thousand"}, id="wrong_type_amount"),
    pytest.param({"department_id": "ENG_DEPT", "amount": 500}, id="missing_id_field"),
    pytest.param({"id": "EXP-BAD-4", "amount": 500}, id="missing_department_field"),
    pytest.param(
        {"id": "100; DROP TABLE Budgets;", "department_id": "ENG_DEPT", "amount": 500},
        id="sql_injection_in_id",
    ),
    pytest.param({"id": "EXP-BAD-5", "department_id": "ENG_DEPT", "amount": 0}, id="zero_amount"),
]


@pytest.mark.parametrize("payload", BAD_PAYLOADS)
def test_expense_creation_rejects_malformed_input(client, seed, payload):
    headers = auth_header(client, "eng_employee")
    resp = client.post("/api/v1/expenses", json=payload, headers=headers)

    assert resp.status_code == 422, (
        f"Expected 422 for payload {payload}, got {resp.status_code}: {resp.text}"
    )


def test_sql_injection_does_not_corrupt_database(client, seed):
    """Even if a malicious payload were accepted, the underlying tables must
    survive intact - confirms parameterized queries are actually in effect."""
    headers = auth_header(client, "eng_employee")
    client.post(
        "/api/v1/expenses",
        json={"id": "100; DROP TABLE Budgets;", "department_id": "ENG_DEPT", "amount": 500},
        headers=headers,
    )

    # Budgets table must still exist and be queryable
    from app.database import SessionLocal
    from app.models import Budget

    db = SessionLocal()
    try:
        budget = db.query(Budget).filter(Budget.department_id == "ENG_DEPT").first()
        assert budget is not None
        assert budget.remaining_budget == 5000.0
    finally:
        db.close()
