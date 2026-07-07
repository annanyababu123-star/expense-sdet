"""Proves HTTPSRedirectMiddleware works, on an isolated app - the shared
app.main.app is already imported with ENFORCE_HTTPS unset by the time
tests run, so toggling the env var here wouldn't apply retroactively."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.httpsredirect import HTTPSRedirectMiddleware


def test_https_redirect_middleware_redirects_http_to_https():
    test_app = FastAPI()
    test_app.add_middleware(HTTPSRedirectMiddleware)

    @test_app.get("/ping")
    def ping():
        return {"ok": True}

    client = TestClient(test_app, base_url="http://testserver")
    resp = client.get("/ping", follow_redirects=False)

    assert resp.status_code in (301, 307, 308)
    assert resp.headers["location"].startswith("https://")


def test_without_middleware_http_is_allowed_through():
    """Confirms the contrast: without the middleware (the default, local-dev
    state), plain HTTP works normally - this is why ENFORCE_HTTPS defaults
    to false rather than always-on, so local development and the test suite
    itself aren't forced onto HTTPS."""
    test_app = FastAPI()

    @test_app.get("/ping")
    def ping():
        return {"ok": True}

    client = TestClient(test_app, base_url="http://testserver")
    resp = client.get("/ping")
    assert resp.status_code == 200
