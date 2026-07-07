"""Confirms only explicitly allowed origins are reflected in CORS
headers, not a silent wildcard."""
from tests.conftest import auth_header


def test_allowed_origin_is_reflected_in_cors_header(client, seed):
    headers = auth_header(client, "eng_employee")
    resp = client.get(
        "/api/v1/auth/login",  # any real route works for checking response headers
        headers={**headers, "Origin": "http://localhost:8501"},
    )
    # A GET on a POST-only route 404s/405s, but CORS headers are added by
    # middleware regardless of the route's own status code - what matters
    # here is only the header, not the endpoint's response.
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:8501"


def test_disallowed_origin_is_not_reflected(client, seed):
    resp = client.options(
        "/api/v1/expenses",
        headers={
            "Origin": "http://evil-attacker-site.com",
            "Access-Control-Request-Method": "POST",
        },
    )
    # An unauthorized origin must NOT be echoed back as an allowed origin
    assert resp.headers.get("access-control-allow-origin") != "http://evil-attacker-site.com"


def test_cors_is_not_wide_open_wildcard(client, seed):
    """The most common CORS misconfiguration is allow_origins=["*"], which
    defeats the purpose entirely. Confirm a random, never-configured origin
    doesn't get blanket-allowed."""
    resp = client.options(
        "/api/v1/expenses",
        headers={
            "Origin": "http://random-origin-that-was-never-configured.com",
            "Access-Control-Request-Method": "POST",
        },
    )
    allowed = resp.headers.get("access-control-allow-origin")
    assert allowed != "*"
    assert allowed != "http://random-origin-that-was-never-configured.com"
