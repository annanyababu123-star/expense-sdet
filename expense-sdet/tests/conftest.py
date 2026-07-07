import os
import pytest
from fastapi.testclient import TestClient
from passlib.context import CryptContext

# Ensure a clean DB file before the app module is even imported.
DB_FILE = os.path.join(os.path.dirname(__file__), "..", "expense_system.db")
if os.path.exists(DB_FILE):
    os.remove(DB_FILE)

from app.main import app  # noqa: E402
from app.database import engine, Base, SessionLocal  # noqa: E402
from app.models import User, Budget, Role  # noqa: E402
from app.rate_limiter import _reset_all_state_for_tests  # noqa: E402

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


@pytest.fixture(autouse=True)
def reset_db():
    """Drop and recreate all tables before every test for full isolation."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    _reset_all_state_for_tests()
    yield


@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def seed(db):
    """Two departments, one employee + two managers each (second manager
    needed for multi-level approval tests)."""
    db.add_all([
        Budget(department_id="ENG_DEPT", remaining_budget=5000.0),
        Budget(department_id="HR_DEPT", remaining_budget=10000.0),
    ])
    db.add_all([
        User(username="eng_employee", hashed_password=pwd_context.hash("pass123"),
             role=Role.EMPLOYEE, department_id="ENG_DEPT"),
        User(username="eng_manager", hashed_password=pwd_context.hash("pass123"),
             role=Role.MANAGER, department_id="ENG_DEPT"),
        User(username="eng_manager2", hashed_password=pwd_context.hash("pass123"),
             role=Role.MANAGER, department_id="ENG_DEPT"),
        User(username="hr_employee", hashed_password=pwd_context.hash("pass123"),
             role=Role.EMPLOYEE, department_id="HR_DEPT"),
        User(username="hr_manager", hashed_password=pwd_context.hash("pass123"),
             role=Role.MANAGER, department_id="HR_DEPT"),
        User(username="hr_manager2", hashed_password=pwd_context.hash("pass123"),
             role=Role.MANAGER, department_id="HR_DEPT"),
    ])
    db.commit()


def auth_header(client, username, password="pass123"):
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
