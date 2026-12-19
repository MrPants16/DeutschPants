"""Shared test setup.

Most tests run the real app against a MySQL/MariaDB database OF ITS OWN, never your real one:

    TEST_DB_DATABASE=german_test pytest

The database must already exist (empty is fine: the app creates its tables). Host, port,
user and password come from TEST_DB_HOST / TEST_DB_PORT / TEST_DB_USER / TEST_DB_PASS,
or else from the normal DB_* settings in .env. Without TEST_DB_DATABASE those tests are
skipped, and the tests refuse to run if it names the same database as DB_DATABASE.
Tests that don't need a database (german.py, password rules ...) always run.

DeepL is never called: a fake stands in for it (FakeDeepl).
"""
import os
import uuid
from collections.abc import Iterator
from types import ModuleType
from typing import Any

import pytest
from dotenv import load_dotenv
from flask.testing import FlaskClient

load_dotenv()  # your .env, so the test database can reuse its host/user/password

TEST_PASSWORD = "correct horse battery"


class FakeTranslation:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeDeepl:
    """Stands in for deepl.DeepLClient. Knows a few translations; everything else
    comes back as "something else". fail=True makes every call raise like DeepL does."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.fail = False
        self.translations: dict[str, str] = {
            "Ich bin hungrig.": "I am hungry.",
            "I am hungry.": "Ich habe Hunger.",
            "Hallo Welt": "Hello world",
        }

    def translate_text(self, text: str, source_lang: str, target_lang: str) -> FakeTranslation:
        import deepl

        self.calls.append((text, target_lang))
        if self.fail:
            raise deepl.DeepLException("internal detail 1234")
        return FakeTranslation(self.translations.get(text, "something else"))


def databaseSettingsForTests() -> dict[str, str] | None:
    """The DB_* settings for the test database, or None when TEST_DB_DATABASE isn't set."""
    name = os.getenv("TEST_DB_DATABASE")
    if not name:
        return None
    if name == os.getenv("DB_DATABASE", "german"):
        pytest.exit(f"TEST_DB_DATABASE is {name!r}, the same as DB_DATABASE: the tests would "
                    "change your real data. Use a separate, empty database.", returncode=2)
    settings = {"DB_DATABASE": name}
    for key in ("HOST", "PORT", "USER", "PASS"):
        value = os.getenv(f"TEST_DB_{key}") or os.getenv(f"DB_{key}")
        if value:
            settings[f"DB_{key}"] = value
    return settings


@pytest.fixture(scope="session")
def appModule() -> Iterator[ModuleType]:
    """The app (app.py), connected to the test database, with DeepL faked."""
    settings = databaseSettingsForTests()
    if settings is None:
        pytest.skip("set TEST_DB_DATABASE to run the tests that need a database")
    os.environ.update(settings)
    os.environ["SECRET_KEY"] = "test-secret-key-" + "x" * 40
    os.environ["DEEPL_KEY"] = "fake:fx"
    for name in ("SESSION_COOKIE_SECURE", "TRUSTED_PROXIES"):
        os.environ.pop(name, None)
    import app as flaskApp

    setattr(flaskApp, "client", FakeDeepl())  # app.client is the DeepL client
    yield flaskApp


@pytest.fixture
def fakeDeepl(appModule: ModuleType) -> FakeDeepl:
    fake = FakeDeepl()
    setattr(appModule, "client", fake)
    return fake


@pytest.fixture(autouse=True)
def cleanTables(request: pytest.FixtureRequest) -> None:
    """Before each database test: no leftover rate-limit counts, DeepL usage or cache."""
    if "appModule" not in request.fixturenames:
        return
    import db

    for table in ("login_attempts", "deepl_usage", "translation_cache"):
        db.execute(f"DELETE FROM {table}")


def setCsrf(client: FlaskClient, base: str = "http://localhost") -> str:
    """Give the client's session a CSRF token (as a page load would) and return it."""
    with client.session_transaction(base_url=base) as session:
        session.setdefault("csrf", "test-token")
        return str(session["csrf"])


def jsonOf(response: Any) -> Any:
    """A response's JSON body (the test fails if it isn't JSON)."""
    data = response.get_json(silent=True)
    assert data is not None, response.get_data(as_text=True)
    return data


def userRow(username: str) -> Any:
    """The users row of an account that exists."""
    import db

    row = db.queryOne("SELECT * FROM users WHERE username = %s", (username,))
    assert row is not None, f"no account {username!r}"
    return row


def postForm(client: FlaskClient, url: str, data: dict[str, Any], **kwargs: Any) -> Any:
    return client.post(url, data={"csrf_token": setCsrf(client), **data}, **kwargs)


def postJson(client: FlaskClient, url: str, body: dict[str, Any], **kwargs: Any) -> Any:
    return client.post(url, json=body, headers={"X-CSRF-Token": setCsrf(client)}, **kwargs)


@pytest.fixture
def client(appModule: ModuleType) -> FlaskClient:
    """A browser that isn't logged in."""
    testClient: FlaskClient = appModule.app.test_client()
    return testClient


@pytest.fixture
def username(appModule: ModuleType) -> Iterator[str]:
    """A fresh account (deleted after the test)."""
    import db

    name = "t" + uuid.uuid4().hex[:12]
    yield name
    db.execute("DELETE FROM users WHERE username = %s", (name,))


@pytest.fixture
def loggedIn(client: FlaskClient, username: str) -> FlaskClient:
    """A browser logged in as `username` (signed up with TEST_PASSWORD)."""
    response = postForm(client, "/register", {"username": username, "email": "",
                                              "password": TEST_PASSWORD, "password2": TEST_PASSWORD})
    assert response.status_code == 302, response.get_data(as_text=True)
    client.get(response.headers["Location"])  # shows (and so uses up) the "Willkommen" message
    return client
