import datetime
import hashlib
import os
import secrets
import warnings
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.service import ServiceError
from app.models import RefreshToken, User

SECRET_KEY = os.environ.get("JWT_SECRET_KEY")
if not SECRET_KEY:
    SECRET_KEY = "dev-only-insecure-secret-CHANGE-ME"
    warnings.warn(
        "JWT_SECRET_KEY environment variable is not set - using an insecure default.",
        RuntimeWarning,
    )
ALGORITHM = "HS256"

# Short-lived: limits how long a stolen access token stays useful.
ACCESS_TOKEN_EXPIRE_MINUTES = 15
REFRESH_TOKEN_EXPIRE_DAYS = 7

bearer_scheme = HTTPBearer()


def create_access_token(user_id: int, role: str, department_id: str) -> str:
    payload = {
        "user_id": user_id,
        "role": role,
        "department_id": department_id,
        "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)) -> dict:
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    return payload


def _hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode()).hexdigest()


def create_refresh_token(db, user_id: int) -> str:
    """Generates a refresh token, storing only its hash in the DB."""
    raw_token = secrets.token_urlsafe(32)
    record = RefreshToken(
        user_id=user_id,
        token_hash=_hash_refresh_token(raw_token),
        expires_at=datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
        revoked=0,
    )
    db.add(record)
    db.commit()
    return raw_token


def verify_and_rotate_refresh_token(db, raw_token: str):
    """Validates a refresh token and rotates it (old one revoked, new one
    issued). Returns (user, new_access_token, new_refresh_token) or raises
    ServiceError."""
    token_hash = _hash_refresh_token(raw_token)
    record = db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()

    now = datetime.datetime.now(datetime.timezone.utc)
    expires_at = record.expires_at if record else None
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=datetime.timezone.utc)

    if not record or record.revoked or (expires_at is not None and expires_at < now):
        raise ServiceError(401, "Invalid or expired refresh token")

    user = db.query(User).filter(User.id == record.user_id).first()
    if not user:
        raise ServiceError(401, "Invalid or expired refresh token")

    record.revoked = 1
    db.commit()

    new_access_token = create_access_token(user.id, user.role.value, user.department_id)
    new_refresh_token = create_refresh_token(db, user.id)
    return user, new_access_token, new_refresh_token


def revoke_refresh_token(db, raw_token: str) -> None:
    """Explicit logout - revokes a refresh token immediately."""
    token_hash = _hash_refresh_token(raw_token)
    record = db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()
    if record:
        record.revoked = 1
        db.commit()
