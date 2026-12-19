"""Security headers, the login cookie, error responses."""
from types import ModuleType

import pytest
from flask.testing import FlaskClient

from conftest import TEST_PASSWORD, postForm, setCsrf


def testSecurityHeaders(client: FlaskClient) -> None:
    headers = client.get("/").headers
    policy = headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in policy
    assert "script-src 'self';" in policy + ";" and "unsafe-inline" not in policy.split("script-src")[1].split(";")[0]
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["X-Content-Type-Options"] == "nosniff"


def testNoInlineScriptsInPages(loggedIn: FlaskClient) -> None:
    for path in ("/", "/settings", "/translator", "/quizes/numbers", "/quizes/sentences", "/grammar"):
        page = loggedIn.get(path).get_data(as_text=True)
        assert "<script>" not in page and " onclick=" not in page and " onsubmit=" not in page, path


def testLoggedInPagesAreNotCached(loggedIn: FlaskClient, client: FlaskClient) -> None:
    assert loggedIn.get("/settings").headers["Cache-Control"] == "no-store"
    assert loggedIn.get("/static/css/base.css").headers.get("Cache-Control") != "no-store"


def loginCookie(appModule: ModuleType, username: str, base: str, headers: dict[str, str] | None = None) -> str:
    fresh = appModule.app.test_client()
    with fresh.session_transaction(base_url=base, headers=headers or {}) as session:
        session["csrf"] = "t"
    response = fresh.post("/login", base_url=base, headers=headers or {},
                          data={"csrf_token": "t", "username": username, "password": TEST_PASSWORD})
    cookies = [c for c in response.headers.getlist("Set-Cookie") if c.startswith("deutschpants_login=")]
    assert cookies, response.get_data(as_text=True)
    return str(cookies[0])


def testCookieIsSecureOnHttpsOnly(loggedIn: FlaskClient, username: str, appModule: ModuleType) -> None:
    assert "Secure" not in loginCookie(appModule, username, "http://192.168.1.10")
    assert "Secure" in loginCookie(appModule, username, "https://deutsch.example")
    assert "HttpOnly" in loginCookie(appModule, username, "http://192.168.1.10")


def testCookieModeAlways(loggedIn: FlaskClient, username: str, appModule: ModuleType,
                         monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(appModule, "SECURE_COOKIE_MODE", "always")
    assert "Secure" in loginCookie(appModule, username, "http://192.168.1.10")


def testLoginRenewsEachVisit(loggedIn: FlaskClient) -> None:
    cookies = loggedIn.get("/progress").headers.getlist("Set-Cookie")
    assert any(c.startswith("deutschpants_login=") and "Expires=" in c for c in cookies)


def testApiErrorsAreJson(client: FlaskClient) -> None:
    notFound = client.get("/api/does-not-exist")
    assert notFound.status_code == 404 and notFound.json == {"error": "Not found."}
    wrongMethod = client.get("/api/der/guess")
    assert wrongMethod.status_code == 405 and wrongMethod.is_json


def testFriendlyNotFoundPage(client: FlaskClient) -> None:
    response = client.get("/does-not-exist")
    assert response.status_code == 404 and "Seite nicht gefunden" in response.get_data(as_text=True)
