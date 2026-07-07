"""A fault injected mid-approval must roll back the whole transaction -
budget deduction included, not just the status change."""
import app.main as main_module
from tests.conftest import auth_header


def test_mid_transaction_failure_rolls_back_cleanly(client, seed, monkeypatch):
    # monkeypatching main.py's _simulate_fault reaches the same code path
    # the live API uses on every approval call.
    eng_headers = auth_header(client, "eng_employee")
    client.post(
        "/api/v1/expenses",
        json={"id": "EXP-CHAOS-1", "department_id": "ENG_DEPT", "amount": 1000},
        headers=eng_headers,
    )

    # Inject a fault right between "budget deducted" and "status committed"
    def boom():
        raise ConnectionError("Simulated DB timeout / network drop")

    monkeypatch.setattr(main_module, "_simulate_fault", boom)

    manager_headers = auth_header(client, "eng_manager")
    resp = client.post("/api/v1/expenses/approve/EXP-CHAOS-1", headers=manager_headers)

    assert resp.status_code == 503

    # --- Verify clean rollback: expense back to PENDING, budget untouched ---
    from app.database import SessionLocal
    from app.models import Expense, Budget, ExpenseStatus

    db = SessionLocal()
    try:
        expense = db.query(Expense).filter(Expense.id == "EXP-CHAOS-1").first()
        assert expense.status == ExpenseStatus.PENDING, (
            "Expense must not be left in a half-approved state after a failed transaction"
        )

        budget = db.query(Budget).filter(Budget.department_id == "ENG_DEPT").first()
        assert budget.remaining_budget == 5000.0, (
            "Budget deduction must be rolled back along with the failed status update"
        )
    finally:
        db.close()

    # Sanity check: after removing the fault, the expense can be approved normally
    monkeypatch.setattr(main_module, "_simulate_fault", lambda: None)
    retry_resp = client.post(f"/api/v1/expenses/approve/EXP-CHAOS-1", headers=manager_headers)
    assert retry_resp.status_code == 200
    assert retry_resp.json()["status"] == "APPROVED"
