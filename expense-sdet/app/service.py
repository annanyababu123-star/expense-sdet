"""Core business logic, shared by the API layer and the Streamlit demo."""
from dataclasses import dataclass
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import User, Expense, Budget, Role, ExpenseStatus, ExpenseApproval
from app.audit import record_audit_log

# Amounts at or above this require a second, distinct manager's approval.
REQUIRES_SECOND_APPROVAL_THRESHOLD = 5000.0


@dataclass
class ServiceError(Exception):
    status_code: int
    detail: str


def _get_username(db: Session, user_id: int) -> str:
    user = db.query(User).filter(User.id == user_id).first()
    return user.username if user else f"user_id={user_id}"


def create_expense(
    db: Session,
    expense_id: str,
    department_id: str,
    amount: float,
    submitted_by: int,
    submitter_department: str,
) -> Expense:
    actor_username = _get_username(db, submitted_by)
    try:
        if amount <= 0:
            raise ServiceError(422, "Amount must be a positive number")
        if db.query(Expense).filter(Expense.id == expense_id).first():
            raise ServiceError(400, "Expense ID already exists")

        if department_id != submitter_department:
            raise ServiceError(403, "Cannot submit an expense under a different department")

        required = 2 if amount >= REQUIRES_SECOND_APPROVAL_THRESHOLD else 1

        expense = Expense(
            id=expense_id,
            department_id=department_id,
            amount=amount,
            status=ExpenseStatus.PENDING,
            submitted_by=submitted_by,
            required_approvals=required,
        )
        db.add(expense)
        db.commit()
        db.refresh(expense)
        record_audit_log(db, actor_username, None, "CREATE_EXPENSE", expense_id, "SUCCESS",
                          detail=f"amount={amount}, requires {required} approval(s)")
        return expense

    except ServiceError as e:
        record_audit_log(db, actor_username, None, "CREATE_EXPENSE", expense_id, "BLOCKED",
                          detail=f"[{e.status_code}] {e.detail}")
        raise


def _check_approver_authorized(db: Session, expense: Expense, approver_role: str, approver_department: str):
    if approver_role != Role.MANAGER.value:
        raise ServiceError(403, "Only managers can approve or reject expenses")
    if expense.department_id != approver_department:
        raise ServiceError(403, "Cannot act on expenses outside your department")


def approve_expense(
    db: Session,
    expense_id: str,
    approver_id: int,
    approver_role: str,
    approver_department: str,
    fault_injector=None,
) -> Expense:
    actor_username = _get_username(db, approver_id)
    try:
        expense = db.query(Expense).filter(Expense.id == expense_id).first()
        if not expense:
            raise ServiceError(404, "Expense not found")

        _check_approver_authorized(db, expense, approver_role, approver_department)

        if expense.status not in (ExpenseStatus.PENDING, ExpenseStatus.PARTIALLY_APPROVED):
            raise ServiceError(400, f"Expense is already {expense.status.value}")

        already_approved = (
            db.query(ExpenseApproval)
            .filter(ExpenseApproval.expense_id == expense_id, ExpenseApproval.approver_id == approver_id)
            .first()
        )
        if already_approved:
            raise ServiceError(400, "You have already approved this expense")

        db.add(ExpenseApproval(expense_id=expense_id, approver_id=approver_id))
        db.flush()

        approvals_so_far = (
            db.query(ExpenseApproval).filter(ExpenseApproval.expense_id == expense_id).count()
        )

        if approvals_so_far < expense.required_approvals:
            expense.status = ExpenseStatus.PARTIALLY_APPROVED
            db.commit()
            db.refresh(expense)
            record_audit_log(
                db, actor_username, approver_role, "APPROVE_EXPENSE", expense_id, "SUCCESS",
                detail=f"partial approval {approvals_so_far}/{expense.required_approvals}",
            )
            return expense

        # Final approval - atomic conditional deduct so two concurrent
        # final approvals can't both pass for the same budget row.
        result = db.execute(
            update(Budget)
            .where(
                Budget.department_id == expense.department_id,
                Budget.remaining_budget >= expense.amount,
            )
            .values(remaining_budget=Budget.remaining_budget - expense.amount)
        )

        if result.rowcount == 0:
            db.rollback()
            raise ServiceError(409, "Insufficient departmental funds")

        if fault_injector is not None:
            fault_injector()

        expense.status = ExpenseStatus.APPROVED
        db.commit()
        db.refresh(expense)
        record_audit_log(db, actor_username, approver_role, "APPROVE_EXPENSE", expense_id, "SUCCESS",
                          detail="final approval - funds deducted")
        return expense

    except ServiceError as e:
        db.rollback()
        record_audit_log(db, actor_username, approver_role, "APPROVE_EXPENSE", expense_id, "BLOCKED",
                          detail=f"[{e.status_code}] {e.detail}")
        raise
    except Exception:
        db.rollback()
        record_audit_log(db, actor_username, approver_role, "APPROVE_EXPENSE", expense_id, "BLOCKED",
                          detail="transaction rolled back due to unexpected failure")
        raise ServiceError(503, "Approval failed, transaction rolled back")


def reject_expense(
    db: Session,
    expense_id: str,
    approver_id: int,
    approver_role: str,
    approver_department: str,
    reason: str = None,
) -> Expense:
    actor_username = _get_username(db, approver_id)
    try:
        expense = db.query(Expense).filter(Expense.id == expense_id).first()
        if not expense:
            raise ServiceError(404, "Expense not found")

        _check_approver_authorized(db, expense, approver_role, approver_department)

        if expense.status in (ExpenseStatus.APPROVED, ExpenseStatus.REJECTED):
            raise ServiceError(400, f"Expense is already {expense.status.value}")

        expense.status = ExpenseStatus.REJECTED
        db.commit()
        db.refresh(expense)
        record_audit_log(db, actor_username, approver_role, "REJECT_EXPENSE", expense_id, "SUCCESS",
                          detail=reason or "no reason given")
        return expense

    except ServiceError as e:
        db.rollback()
        record_audit_log(db, actor_username, approver_role, "REJECT_EXPENSE", expense_id, "BLOCKED",
                          detail=f"[{e.status_code}] {e.detail}")
        raise
