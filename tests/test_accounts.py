"""Sign-up, log-in and the Konto actions (accounts.py)."""
import re
from types import ModuleType

import pytest
from flask.testing import FlaskClient

import accounts
from conftest import TEST_PASSWORD, postForm


# ----- Rules that need no database -----

@pytest.mark.parametrize("password, problem", [
    ("short", "at least"),
    ("1234567890", "too easy"),
    ("aaaaaaaaaaaa", "too easy"),
    ("my name is tester!", "can't contain your username"),
    ("correct horse battery", None),
])
def testPasswordRules(password: str, problem: str | None) -> None:
    result = accounts.passwordProblem("tester", password, password)
    assert (result is None) if problem is None else (problem in (result or ""))


def testPasswordsMustMatch() -> None:
    assert "don't match" in (accounts.passwordProblem("x", "correct horse battery", "correct horse batterz") or "")


@pytest.mark.parametrize("email, fine", [
    ("", True), ("max@web.de", True), ("nope", False), ("a@b", False), ("a b@c.de", False), ("x" * 250 + "@a.de", False),
])
def testEmailRules(email: str, fine: bool) -> None:
    assert (accounts.emailProblem(email) is None) == fine


@pytest.mark.parametrize("name, fine", [("max_1", True), ("ab", False), ("Max", False), ("admin", False), ("mäx", False)])
def testUsernameRules(name: str, fine: bool) -> None:
    assert (accounts.usernameProblem(name) is None) == fine


# ----- Sign-up and log-in -----

def isLoggedInAs(client: FlaskClient, username: str) -> bool:
    return f'class="account-name">{username}<' in client.get("/settings").get_data(as_text=True)


def testSignUpLogsIn(loggedIn: FlaskClient, username: str) -> None:
    assert isLoggedInAs(loggedIn, username)


def testSignUpWithEmail(client: FlaskClient, username: str) -> None:
    import db

    postForm(client, "/register", {"username": username, "email": " max@web.de ",
                                   "password": TEST_PASSWORD, "password2": TEST_PASSWORD})
    assert db.query_one("SELECT email FROM users WHERE username = %s", (username,))["email"] == "max@web.de"


def testSignUpWithBadEmailIsRefused(client: FlaskClient, username: str) -> None:
    import db

    response = postForm(client, "/register", {"username": username, "email": "nope",
                                              "password": TEST_PASSWORD, "password2": TEST_PASSWORD})
    assert response.status_code == 400
    assert db.query_one("SELECT id FROM users WHERE username = %s", (username,)) is None


def testLogInWithUsername(loggedIn: FlaskClient, username: str, client: FlaskClient, appModule: ModuleType) -> None:
    fresh = appModule.app.test_client()
    postForm(fresh, "/login", {"username": username.upper(), "password": TEST_PASSWORD})
    assert isLoggedInAs(fresh, username)


def testWrongPasswordSameMessageAsUnknownUser(loggedIn: FlaskClient, username: str, appModule: ModuleType) -> None:
    fresh = appModule.app.test_client()
    wrongPassword = postForm(fresh, "/login", {"username": username, "password": "wrong password!!"})
    unknownUser = postForm(fresh, "/login", {"username": "nobody_here", "password": "wrong password!!"})
    assert "Wrong username or password." in wrongPassword.get_data(as_text=True)
    assert "Wrong username or password." in unknownUser.get_data(as_text=True)


def testLoginLockout(loggedIn: FlaskClient, username: str, appModule: ModuleType) -> None:
    fresh = appModule.app.test_client()
    for _ in range(accounts.LOGIN_FAILS_PER_USERNAME):
        postForm(fresh, "/login", {"username": username, "password": "wrong password!!"})
    response = postForm(fresh, "/login", {"username": username, "password": TEST_PASSWORD})
    assert "Too many failed attempts" in response.get_data(as_text=True)


def testPostWithoutCsrfTokenIsRefused(client: FlaskClient, username: str) -> None:
    response = client.post("/register", data={"username": username, "password": TEST_PASSWORD,
                                              "password2": TEST_PASSWORD})
    assert response.status_code == 400


def testLogout(loggedIn: FlaskClient, username: str) -> None:
    postForm(loggedIn, "/logout", {})
    assert not isLoggedInAs(loggedIn, username)


# ----- Konto (account) actions -----

def flashMessage(response: object) -> str:
    match = re.search(r'class="flash flash-\w+"[^>]*>([^<]*)', response.get_data(as_text=True))  # type: ignore[attr-defined]
    return match.group(1) if match else ""


def testChangeEmail(loggedIn: FlaskClient, username: str) -> None:
    import db

    stored = lambda: db.query_one("SELECT email FROM users WHERE username = %s", (username,))["email"]
    postForm(loggedIn, "/account/email", {"email": "neu@gmx.de", "current": TEST_PASSWORD})
    assert stored() == "neu@gmx.de"
    postForm(loggedIn, "/account/email", {"email": "hacker@evil.com", "current": "wrong password!!"})
    assert stored() == "neu@gmx.de"
    postForm(loggedIn, "/account/email", {"email": "kaputt", "current": TEST_PASSWORD})
    assert stored() == "neu@gmx.de"
    postForm(loggedIn, "/account/email", {"email": "", "current": TEST_PASSWORD})
    assert stored() is None


def testMessageShowsUnderKontoHeading(loggedIn: FlaskClient) -> None:
    response = postForm(loggedIn, "/account/email", {"email": "x@y.de", "current": "wrong password!!"},
                        follow_redirects=True)
    page = response.get_data(as_text=True)
    assert flashMessage(response) == "Your current password is wrong."
    assert page.index("flash flash-bad") > page.index('id="konto"')


def testChangePassword(loggedIn: FlaskClient, username: str, appModule: ModuleType) -> None:
    newPassword = "another long passphrase"
    response = postForm(loggedIn, "/account/password", {"current": TEST_PASSWORD, "password": newPassword,
                                                        "password2": newPassword}, follow_redirects=True)
    assert "Password changed" in flashMessage(response)
    fresh = appModule.app.test_client()
    postForm(fresh, "/login", {"username": username, "password": newPassword})
    assert isLoggedInAs(fresh, username)


def testNewPasswordMustDiffer(loggedIn: FlaskClient) -> None:
    response = postForm(loggedIn, "/account/password", {"current": TEST_PASSWORD, "password": TEST_PASSWORD,
                                                        "password2": TEST_PASSWORD}, follow_redirects=True)
    assert "same as your current one" in flashMessage(response)


def testLogoutEverywhere(loggedIn: FlaskClient, username: str, appModule: ModuleType) -> None:
    otherDevice = appModule.app.test_client()
    postForm(otherDevice, "/login", {"username": username, "password": TEST_PASSWORD})
    assert isLoggedInAs(otherDevice, username)
    postForm(loggedIn, "/account/logout-everywhere", {})
    assert isLoggedInAs(loggedIn, username)          # this device stays
    assert not isLoggedInAs(otherDevice, username)   # every other one is out


def testExportData(loggedIn: FlaskClient, username: str) -> None:
    response = loggedIn.get("/account/export")
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json["account"]["username"] == username


def testDeleteAccount(loggedIn: FlaskClient, username: str) -> None:
    import db

    postForm(loggedIn, "/account/delete", {"current": "wrong password!!"})
    assert db.query_one("SELECT id FROM users WHERE username = %s", (username,)) is not None
    postForm(loggedIn, "/account/delete", {"current": TEST_PASSWORD})
    assert db.query_one("SELECT id FROM users WHERE username = %s", (username,)) is None


def testKontoNeedsLogin(client: FlaskClient) -> None:
    response = postForm(client, "/account/logout-everywhere", {})
    assert response.status_code == 302 and "/login" in response.headers["Location"]
