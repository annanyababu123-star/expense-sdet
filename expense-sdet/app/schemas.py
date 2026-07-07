from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


class ExpenseCreate(BaseModel):
    id: str
    department_id: str
    amount: float = Field(..., gt=0, description="Must be a positive number")

    @field_validator("id", "department_id")
    @classmethod
    def no_sql_injection_chars(cls, v: str) -> str:
        # Defense-in-depth on top of parameterized queries (which are the
        # actual SQL injection protection here).
        banned = [";", "--", "DROP", "DELETE", "'", '"']
        upper_v = v.upper()
        if any(tok in upper_v for tok in banned):
            raise ValueError("invalid characters in field")
        return v


class RejectRequest(BaseModel):
    reason: str = None


class ExpenseOut(BaseModel):
    id: str
    department_id: str
    amount: float
    status: str

    class Config:
        from_attributes = True
