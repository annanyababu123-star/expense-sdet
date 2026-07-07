"""An edited JWT payload (e.g. self-promoted role) must be rejected -
JWTs are signed, not encrypted, so tampering breaks the signature."""
import base64
import json
from tests.conftest import auth_header


def _b64_decode(s: str) -> bytes:
    padded = s + "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(padded)


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def test_tampered_role_claim_is_rejected(client, seed):
    # Real, validly-signed token for a low-privilege employee
    headers = auth_header(client, "eng_employee")
    token = headers["Authorization"].split(" ")[1]

    header_b64, payload_b64, signature_b64 = token.split(".")
    payload = json.loads(_b64_decode(payload_b64))
    assert payload["role"] == "EMPLOYEE"

    # The attack: read the (unencrypted) payload, edit the role, re-encode,
    # and reattach the ORIGINAL signature since we don't have the secret
    # key to produce a new matching one.
    payload["role"] = "MANAGER"
    tampered_payload_b64 = _b64_encode(json.dumps(payload).encode())
    tampered_token = f"{header_b64}.{tampered_payload_b64}.{signature_b64}"

    resp = client.post(
        "/api/v1/expenses/approve/EXP-DOES-NOT-MATTER",
        headers={"Authorization": f"Bearer {tampered_token}"},
    )

    # Must be rejected outright as an invalid token - not treated as a
    # valid MANAGER, not even reaching the "expense not found" logic.
    assert resp.status_code == 401
    assert "invalid" in resp.json()["detail"].lower() or "expired" in resp.json()["detail"].lower()


def test_tampered_department_claim_is_rejected(client, seed):
    # Same attack, different field: an HR employee trying to grant
    # themselves ENG_DEPT access to bypass the department-spoofing check.
    headers = auth_header(client, "hr_employee")
    token = headers["Authorization"].split(" ")[1]

    header_b64, payload_b64, signature_b64 = token.split(".")
    payload = json.loads(_b64_decode(payload_b64))
    payload["department_id"] = "ENG_DEPT"
    tampered_payload_b64 = _b64_encode(json.dumps(payload).encode())
    tampered_token = f"{header_b64}.{tampered_payload_b64}.{signature_b64}"

    resp = client.post(
        "/api/v1/expenses",
        json={"id": "EXP-SPOOF-VIA-JWT", "department_id": "ENG_DEPT", "amount": 500},
        headers={"Authorization": f"Bearer {tampered_token}"},
    )
    assert resp.status_code == 401


def test_completely_garbage_token_is_rejected(client, seed):
    resp = client.post(
        "/api/v1/expenses/approve/EXP-1",
        headers={"Authorization": "Bearer not.a.real.jwt.at.all"},
    )
    assert resp.status_code == 401


def test_missing_token_is_rejected(client, seed):
    resp = client.post("/api/v1/expenses/approve/EXP-1")
    assert resp.status_code in (401, 403)  # FastAPI's HTTPBearer returns 403 if header is missing entirely
