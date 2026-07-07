"""Two simultaneous approvals against a budget that can only cover one -
exactly one must succeed, final budget must be exact."""
from concurrent.futures import ThreadPoolExecutor
from tests.conftest import auth_header


def test_dual_approval_race_condition(client, seed):
    eng_headers = auth_header(client, "eng_employee")

    for exp_id in ("EXP-A", "EXP-B"):
        resp = client.post(
            "/api/v1/expenses",
            json={"id": exp_id, "department_id": "ENG_DEPT", "amount": 4000},
            headers=eng_headers,
        )
        assert resp.status_code == 201

    manager_headers = auth_header(client, "eng_manager")

    def approve(exp_id):
        return client.post(f"/api/v1/expenses/approve/{exp_id}", headers=manager_headers)

    with ThreadPoolExecutor(max_workers=2) as pool:
        future_a = pool.submit(approve, "EXP-A")
        future_b = pool.submit(approve, "EXP-B")
        resp_a = future_a.result()
        resp_b = future_b.result()

    statuses = sorted([resp_a.status_code, resp_b.status_code])
    # Exactly one must succeed (200), the other must be rejected (409)
    assert statuses == [200, 409], f"Got {resp_a.status_code} and {resp_b.status_code}"

    # Final budget must be exactly $1,000 - not negative, not double-approved
    remaining = _get_remaining_budget(client, manager_headers, "ENG_DEPT")
    assert remaining == 1000.0


def _get_remaining_budget(client, headers, department_id):
    # No dedicated "GET budget" endpoint exists yet, so we check DB state
    # directly. In a fuller build this would be replaced with a real
    # GET /api/v1/budgets/{department_id} endpoint.
    from app.database import SessionLocal
    from app.models import Budget

    db = SessionLocal()
    try:
        budget = db.query(Budget).filter(Budget.department_id == department_id).first()
        return budget.remaining_budget
    finally:
        db.close()
