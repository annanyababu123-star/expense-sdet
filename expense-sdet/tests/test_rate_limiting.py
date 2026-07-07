"""After too many failed attempts, further logins are blocked for a
cooldown window, even with the correct password."""
from app.rate_limiter import MAX_FAILED_ATTEMPTS


def test_lockout_after_max_failed_attempts(client, seed):
    for _ in range(MAX_FAILED_ATTEMPTS):
        resp = client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "wrong"})
        assert resp.status_code == 401

    # One more failure past the limit - should now be locked out
    locked_resp = client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "wrong"})
    assert locked_resp.status_code == 429


def test_lockout_blocks_even_the_correct_password(client, seed):
    for _ in range(MAX_FAILED_ATTEMPTS):
        client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "wrong"})

    # Now try the CORRECT password - should still be locked out
    resp = client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "pass123"})
    assert resp.status_code == 429


def test_successful_login_resets_failure_count(client, seed):
    # A couple of failures, then a success, should reset the counter
    client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "wrong"})
    client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "wrong"})

    good_resp = client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "pass123"})
    assert good_resp.status_code == 200

    # Should be able to fail again without being immediately locked out,
    # since the successful login reset the counter
    resp = client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "wrong"})
    assert resp.status_code == 401  # not 429


def test_lockout_is_per_username_not_global(client, seed):
    for _ in range(MAX_FAILED_ATTEMPTS + 1):
        client.post("/api/v1/auth/login", json={"username": "eng_employee", "password": "wrong"})

    # A different user should be unaffected by eng_employee's lockout
    resp = client.post("/api/v1/auth/login", json={"username": "hr_employee", "password": "pass123"})
    assert resp.status_code == 200
