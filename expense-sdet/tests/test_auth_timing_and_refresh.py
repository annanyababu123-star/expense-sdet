"""
Tests for the username-enumeration timing fix and the refresh token flow
(short-lived access tokens + rotatable, revocable refresh tokens).
"""
import time
from tests.conftest import auth_header


def test_login_timing_is_similar_for_existing_and_nonexistent_usernames(client, seed):
    """Response time shouldn't differ by an order of magnitude between a
    real and fake username - that gap was the original exploitable bug."""
    times_existing = []
    times_fake = []
    for i in range(3):
        start = time.perf_counter()
        client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "wrongpass"})
        times_existing.append(time.perf_counter() - start)

        start = time.perf_counter()
        client.post("/api/v1/auth/login", json={"username": f"nonexistent_user_{i}", "password": "wrongpass"})
        times_fake.append(time.perf_counter() - start)

    avg_existing = sum(times_existing) / len(times_existing)
    avg_fake = sum(times_fake) / len(times_fake)
    # Same order of magnitude - not a 50-100x gap like the original bug
    assert avg_fake > avg_existing * 0.3, (
        f"Non-existent username responded suspiciously fast ({avg_fake*1000:.1f}ms vs "
        f"{avg_existing*1000:.1f}ms) - the timing side-channel may have regressed"
    )


def test_login_returns_both_access_and_refresh_tokens(client, seed):
    resp = client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "pass123"})
    assert resp.status_code == 200
    body = resp.json()
    assert "access_token" in body
    assert "refresh_token" in body
    assert body["access_token"] != body["refresh_token"]


def test_refresh_token_issues_new_access_token(client, seed):
    login_resp = client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "pass123"})
    refresh_token = login_resp.json()["refresh_token"]

    refresh_resp = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_resp.status_code == 200
    assert "access_token" in refresh_resp.json()
    assert "refresh_token" in refresh_resp.json()


def test_refresh_token_is_rotated_old_one_becomes_invalid(client, seed):
    """Rotation means a refresh token can only be used once."""
    login_resp = client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "pass123"})
    old_refresh_token = login_resp.json()["refresh_token"]

    first_use = client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh_token})
    assert first_use.status_code == 200

    second_use = client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh_token})
    assert second_use.status_code == 401


def test_invalid_refresh_token_is_rejected(client, seed):
    resp = client.post("/api/v1/auth/refresh", json={"refresh_token": "not-a-real-token"})
    assert resp.status_code == 401


def test_logout_revokes_refresh_token(client, seed):
    login_resp = client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "pass123"})
    refresh_token = login_resp.json()["refresh_token"]

    logout_resp = client.post("/api/v1/auth/logout", json={"refresh_token": refresh_token})
    assert logout_resp.status_code == 200

    # The refresh token must no longer work after logout
    resp = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert resp.status_code == 401


def test_access_token_still_works_normally_for_api_calls(client, seed):
    """Sanity check: shortening the access token lifetime shouldn't break
    normal usage within that window."""
    headers = auth_header(client, "eng_employee")
    resp = client.post("/api/v1/expenses", json={"id": "EXP-REFRESH-TEST", "department_id": "ENG_DEPT", "amount": 100},
                        headers=headers)
    assert resp.status_code == 201
