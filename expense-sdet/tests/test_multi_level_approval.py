"""Multi-level approval: expenses at/above the threshold need two
distinct managers' sign-off before funds move."""
from tests.conftest import auth_header


def test_small_expense_needs_only_one_approval(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-SMALL", "department_id": "ENG_DEPT", "amount": 1000},
                headers=eng_headers)

    manager_headers = auth_header(client, "eng_manager")
    resp = client.post("/api/v1/expenses/approve/EXP-SMALL", headers=manager_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "APPROVED"


def test_large_expense_requires_two_distinct_managers(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-LARGE", "department_id": "ENG_DEPT", "amount": 5000},
                headers=eng_headers)

    manager1_headers = auth_header(client, "eng_manager")
    resp1 = client.post("/api/v1/expenses/approve/EXP-LARGE", headers=manager1_headers)
    assert resp1.status_code == 200
    assert resp1.json()["status"] == "PARTIALLY_APPROVED", "First approval on a large expense should not fully approve it"

    from app.database import SessionLocal
    from app.models import Budget
    db = SessionLocal()
    try:
        budget = db.query(Budget).filter(Budget.department_id == "ENG_DEPT").first()
        assert budget.remaining_budget == 5000.0, "Budget should be untouched until the SECOND approval"
    finally:
        db.close()

    manager2_headers = auth_header(client, "eng_manager2")
    resp2 = client.post("/api/v1/expenses/approve/EXP-LARGE", headers=manager2_headers)
    assert resp2.status_code == 200
    assert resp2.json()["status"] == "APPROVED"

    db = SessionLocal()
    try:
        budget = db.query(Budget).filter(Budget.department_id == "ENG_DEPT").first()
        assert budget.remaining_budget == 0.0, "Budget should be deducted only after the second, final approval"
    finally:
        db.close()


def test_same_manager_cannot_approve_twice_to_fake_second_signoff(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-LARGE2", "department_id": "ENG_DEPT", "amount": 5000},
                headers=eng_headers)

    manager_headers = auth_header(client, "eng_manager")
    resp1 = client.post("/api/v1/expenses/approve/EXP-LARGE2", headers=manager_headers)
    assert resp1.json()["status"] == "PARTIALLY_APPROVED"

    # Same manager tries to approve again to fake a "second" signoff
    resp2 = client.post("/api/v1/expenses/approve/EXP-LARGE2", headers=manager_headers)
    assert resp2.status_code == 400
    assert "already approved" in resp2.json()["detail"].lower()


def test_rejection_at_any_stage_blocks_further_approval(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-LARGE3", "department_id": "ENG_DEPT", "amount": 5000},
                headers=eng_headers)

    manager1_headers = auth_header(client, "eng_manager")
    client.post("/api/v1/expenses/approve/EXP-LARGE3", headers=manager1_headers)  # first approval, now PARTIALLY_APPROVED

    # Second manager rejects instead of approving
    manager2_headers = auth_header(client, "eng_manager2")
    reject_resp = client.post("/api/v1/expenses/reject/EXP-LARGE3", json={"reason": "not justified"},
                               headers=manager2_headers)
    assert reject_resp.status_code == 200
    assert reject_resp.json()["status"] == "REJECTED"

    # No further approval should be possible after rejection
    late_approve = client.post("/api/v1/expenses/approve/EXP-LARGE3", headers=manager1_headers)
    assert late_approve.status_code == 400


def test_failed_final_approval_does_not_consume_approvers_slot(client, seed):
    """A failed final approval must roll back the ExpenseApproval record
    too, so the approver can retry once the underlying issue is fixed."""
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-INSUFFICIENT", "department_id": "ENG_DEPT", "amount": 6000},
                headers=eng_headers)

    manager1_headers = auth_header(client, "eng_manager")
    resp1 = client.post("/api/v1/expenses/approve/EXP-INSUFFICIENT", headers=manager1_headers)
    assert resp1.json()["status"] == "PARTIALLY_APPROVED"

    manager2_headers = auth_header(client, "eng_manager2")
    resp2 = client.post("/api/v1/expenses/approve/EXP-INSUFFICIENT", headers=manager2_headers)
    assert resp2.status_code == 409  # ENG_DEPT only has 5000, expense needs 6000

    from app.database import SessionLocal
    from app.models import ExpenseApproval
    db = SessionLocal()
    try:
        count = db.query(ExpenseApproval).filter(ExpenseApproval.expense_id == "EXP-INSUFFICIENT").count()
        assert count == 1, "Failed final approval should not leave a stray ExpenseApproval row"
    finally:
        db.close()

    # Manager2 must be able to retry (not blocked by "already approved")
    resp3 = client.post("/api/v1/expenses/approve/EXP-INSUFFICIENT", headers=manager2_headers)
    assert resp3.status_code == 409  # still insufficient funds, but NOT "already approved" (400)
