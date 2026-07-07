"""Confirms BLOCKED attempts (not just successes) are logged."""
from tests.conftest import auth_header
from app.database import SessionLocal
from app.models import AuditLog


def _get_logs(action=None, outcome=None):
    db = SessionLocal()
    try:
        q = db.query(AuditLog)
        if action:
            q = q.filter(AuditLog.action == action)
        if outcome:
            q = q.filter(AuditLog.outcome == outcome)
        return q.all()
    finally:
        db.close()


def test_successful_approval_is_logged(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-LOG1", "department_id": "ENG_DEPT", "amount": 500},
                headers=eng_headers)
    manager_headers = auth_header(client, "eng_manager")
    client.post("/api/v1/expenses/approve/EXP-LOG1", headers=manager_headers)

    logs = _get_logs(action="APPROVE_EXPENSE", outcome="SUCCESS")
    assert any(l.target_expense_id == "EXP-LOG1" and l.actor_username == "eng_manager" for l in logs)


def test_blocked_idor_attempt_is_logged_not_just_rejected(client, seed):
    """This is the whole point of the audit log: an attack that gets a 403
    must still leave a permanent record, not just vanish."""
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-LOG2", "department_id": "ENG_DEPT", "amount": 500},
                headers=eng_headers)

    hr_manager_headers = auth_header(client, "hr_manager")
    resp = client.post("/api/v1/expenses/approve/EXP-LOG2", headers=hr_manager_headers)
    assert resp.status_code == 403

    logs = _get_logs(action="APPROVE_EXPENSE", outcome="BLOCKED")
    matching = [l for l in logs if l.target_expense_id == "EXP-LOG2" and l.actor_username == "hr_manager"]
    assert len(matching) == 1
    assert "department" in matching[0].detail.lower()


def test_blocked_department_spoofing_attempt_is_logged(client, seed):
    hr_headers = auth_header(client, "hr_employee")
    resp = client.post("/api/v1/expenses", json={"id": "EXP-LOG3", "department_id": "ENG_DEPT", "amount": 500},
                        headers=hr_headers)
    assert resp.status_code == 403

    logs = _get_logs(action="CREATE_EXPENSE", outcome="BLOCKED")
    matching = [l for l in logs if l.target_expense_id == "EXP-LOG3" and l.actor_username == "hr_employee"]
    assert len(matching) == 1


def test_rejection_is_logged_with_reason(client, seed):
    eng_headers = auth_header(client, "eng_employee")
    client.post("/api/v1/expenses", json={"id": "EXP-LOG4", "department_id": "ENG_DEPT", "amount": 500},
                headers=eng_headers)
    manager_headers = auth_header(client, "eng_manager")
    client.post("/api/v1/expenses/reject/EXP-LOG4", json={"reason": "missing receipt"}, headers=manager_headers)

    logs = _get_logs(action="REJECT_EXPENSE", outcome="SUCCESS")
    matching = [l for l in logs if l.target_expense_id == "EXP-LOG4"]
    assert len(matching) == 1
    assert matching[0].detail == "missing receipt"
