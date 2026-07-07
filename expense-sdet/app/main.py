import os
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.httpsredirect import HTTPSRedirectMiddleware
from sqlalchemy.orm import Session
from passlib.context import CryptContext

from app.database import get_db, engine, Base
from app.models import User
from app.schemas import LoginRequest, LoginResponse, ExpenseCreate, ExpenseOut, RejectRequest, RefreshRequest, LogoutRequest
from app.auth import create_access_token, decode_token, create_refresh_token, verify_and_rotate_refresh_token, revoke_refresh_token
from app.service import create_expense as svc_create_expense
from app.service import approve_expense as svc_approve_expense
from app.service import reject_expense as svc_reject_expense
from app.service import ServiceError
from app.rate_limiter import is_locked_out, record_failed_attempt, reset_attempts, LOCKOUT_SECONDS

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Expense Compliance System")
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Verifying against this fixed dummy hash when a username doesn't exist
# keeps login response time constant, closing a timing side-channel that
# would otherwise reveal which usernames are real.
_DUMMY_HASH = pwd_context.hash("dummy-password-for-constant-time-comparison")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:8501", "http://localhost:8000"],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# Opt-in via env var so local dev and the test suite aren't forced onto HTTPS.
if os.environ.get("ENFORCE_HTTPS", "false").lower() == "true":
    app.add_middleware(HTTPSRedirectMiddleware)


def _simulate_fault():
    pass


@app.post("/api/v1/auth/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    if is_locked_out(payload.username):
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed login attempts. Try again in {LOCKOUT_SECONDS} seconds.",
        )

    user = db.query(User).filter(User.username == payload.username).first()

    hash_to_check = user.hashed_password if user else _DUMMY_HASH
    password_ok = pwd_context.verify(payload.password, hash_to_check)

    if not user or not password_ok:
        record_failed_attempt(payload.username)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    reset_attempts(payload.username)
    access_token = create_access_token(user.id, user.role.value, user.department_id)
    refresh_token = create_refresh_token(db, user.id)
    return LoginResponse(access_token=access_token, refresh_token=refresh_token)


@app.post("/api/v1/auth/refresh", response_model=LoginResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)):
    try:
        user, new_access_token, new_refresh_token = verify_and_rotate_refresh_token(db, payload.refresh_token)
        return LoginResponse(access_token=new_access_token, refresh_token=new_refresh_token)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)


@app.post("/api/v1/auth/logout")
def logout(payload: LogoutRequest, db: Session = Depends(get_db)):
    revoke_refresh_token(db, payload.refresh_token)
    return {"detail": "Logged out"}


@app.post("/api/v1/expenses", response_model=ExpenseOut, status_code=201)
def create_expense_endpoint(
    payload: ExpenseCreate,
    db: Session = Depends(get_db),
    claims: dict = Depends(decode_token),
):
    try:
        return svc_create_expense(
            db, payload.id, payload.department_id, payload.amount,
            claims["user_id"], claims["department_id"],
        )
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)


@app.post("/api/v1/expenses/approve/{expense_id}", response_model=ExpenseOut)
def approve_expense_endpoint(
    expense_id: str,
    db: Session = Depends(get_db),
    claims: dict = Depends(decode_token),
):
    try:
        return svc_approve_expense(
            db, expense_id, claims["user_id"], claims["role"], claims["department_id"],
            fault_injector=_simulate_fault,
        )
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)


@app.post("/api/v1/expenses/reject/{expense_id}", response_model=ExpenseOut)
def reject_expense_endpoint(
    expense_id: str,
    payload: RejectRequest = None,
    db: Session = Depends(get_db),
    claims: dict = Depends(decode_token),
):
    reason = payload.reason if payload else None
    try:
        return svc_reject_expense(
            db, expense_id, claims["user_id"], claims["role"], claims["department_id"], reason=reason,
        )
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)
