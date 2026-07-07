from app.models import AuditLog


def record_audit_log(db, actor_username: str, actor_role: str, action: str,
                      target_expense_id: str, outcome: str, detail: str = None) -> AuditLog:
    """Writes one audit log entry - called for both successful and blocked actions."""
    entry = AuditLog(
        actor_username=actor_username,
        actor_role=actor_role,
        action=action,
        target_expense_id=target_expense_id,
        outcome=outcome,
        detail=detail,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry
