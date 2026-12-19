"""Accounts: sign up, log in/out, the Konto (account) actions, and the security around them.

What is stored about a user: username, password hash, created date, an email address
if they gave one (optional; you always log in with your username), and their own
progress/answers/settings. No IP history, no last-login time.

Security in short:
  - Passwords are hashed with scrypt (werkzeug); the password itself is never stored or logged.
  - Usernames are a-z 0-9 _ . - only, so look-alike names (Cyrillic "а", "ä" vs "a") can't exist.
  - Wrong username and wrong password give the same message.
  - Failed logins are rate limited per username and per (hashed) IP; sign-ups per IP.
  - Every POST needs the CSRF token from the page, so other sites can't post as you.
  - Changing your password, or "Überall abmelden", logs out every other device (session_version).

There are no admin accounts on this site: every account is a normal learner.
Progress from before accounts existed is moved to an account by hand, on the server:
    python migrations.py claim-old-data <username>
"""
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any, Callable, ParamSpec

import pymysql
from flask import (Blueprint, Response, abort, current_app, flash, g, jsonify, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from flask.typing import ResponseReturnValue

from db import Row, execute, query, queryCount, queryOne

bp = Blueprint("accounts", __name__)

USERNAME_PATTERN = re.compile(r"[a-z0-9_.-]{3,30}")
RESERVED_USERNAMES = {"admin", "administrator", "root", "guest", "gast", "system", "deutschpants"}
EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")  # a simple sanity check, not full RFC 5322
EMAIL_MAX = 254
PASSWORD_MIN = 10
PASSWORD_MAX = 128  # long enough for any passphrase; stops huge inputs slowing scrypt down

LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_FAILS_PER_USERNAME = 5   # failed logins for one username within LOGIN_WINDOW
LOGIN_FAILS_PER_IP = 20        # failed logins from one IP within LOGIN_WINDOW (higher: shared networks)
SIGNUP_WINDOW = timedelta(hours=1)
SIGNUPS_PER_IP = 5
ATTEMPTS_KEPT = timedelta(hours=24)

# Well-known passwords of 10+ characters (shorter ones are already refused)
COMMON_PASSWORDS = {
    "1234567890", "0123456789", "12345678910", "1111111111", "0000000000", "9876543210",
    "qwertyuiop", "qwertzuiop", "asdfghjkl1", "1q2w3e4r5t", "1qaz2wsx3edc", "zaq12wsxcde",
    "qwerty1234", "qwerty12345", "qwerty123456", "password12", "password123", "password1234",
    "passwort12", "passwort123", "passwort1234", "iloveyou12", "iloveyou123", "abcdefghij",
    "abc1234567", "administrator", "welcome123", "letmein123", "football123", "hallo12345",
    "hallo123456", "deutschland", "deutschpants", "starwars12", "superman12", "princess12",
    "sunshine12", "monkey12345", "dragon1234", "baseball12", "trustno1234", "changeme123",
}

# A real hash to check against when the username doesn't exist, so a wrong username
# takes as long as a wrong password (no timing hint about which accounts exist)
DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# ===================== Helpers other modules use =====================

def currentUserId() -> int | None:
    """The logged-in user's id, or None for a guest."""
    user = g.get("user")
    return user["id"] if user else None


ViewArgs = ParamSpec("ViewArgs")


def loginRequired(view: Callable[ViewArgs, ResponseReturnValue]) -> Callable[ViewArgs, ResponseReturnValue]:
    """Send guests to the login page instead of running the view."""
    @wraps(view)
    def wrapped(*args: ViewArgs.args, **kwargs: ViewArgs.kwargs) -> ResponseReturnValue:
        if not g.get("user"):
            return redirect(url_for("accounts.login"))
        return view(*args, **kwargs)
    return wrapped


def utcNow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def normalizeUsername(raw: str) -> str:
    return (raw or "").strip().lower()


# ===================== Session, CSRF =====================

def csrfToken() -> str:
    """The page's CSRF token (made once per session). Forms send it as csrf_token,
    fetch() calls as an X-CSRF-Token header (added by base.js)."""
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return str(session["csrf"])


@bp.before_app_request
def loadUser() -> None:
    """Put the logged-in user in g.user (None for guests). A session from before a
    password change (old session_version) or of a deleted user is thrown away."""
    g.user = None
    if request.endpoint == "static":
        return
    userId = session.get("user_id")
    if userId is None:
        return
    row = queryOne("SELECT id, username, email, created_at, session_version FROM users WHERE id = %s",
                    (userId,))
    if row is None or row["session_version"] != session.get("sv"):
        session.clear()
        return
    g.user = row


@bp.before_app_request
def checkCsrf() -> ResponseReturnValue | None:
    """Reject any POST that doesn't carry this session's CSRF token."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token") or ""
    expected = session.get("csrf") or ""
    if not sent or not expected or not hmac.compare_digest(sent, expected):
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({"error": "Your session expired. Reload the page and try again."}), 400
        abort(400, "Your session expired. Go back, reload the page and try again.")
    return None


@bp.app_context_processor
def accountContext() -> dict[str, Any]:
    return {"currentUser": g.get("user"), "csrfToken": csrfToken}


def userForSession(userId: int) -> Row:
    """The columns startSession needs, for a user that exists."""
    user = queryOne("SELECT id, username, session_version FROM users WHERE id = %s", (userId,))
    if user is None:
        raise LookupError(f"no user with id {userId}")
    return user


def startSession(user: Row) -> None:
    """Log a user in. The old session is wiped first (no session fixation),
    and a new CSRF token is made."""
    session.clear()
    session.permanent = True  # lasts PERMANENT_SESSION_LIFETIME (30 days)
    session["user_id"] = user["id"]
    session["sv"] = user["session_version"]
    session["csrf"] = secrets.token_urlsafe(32)


# ===================== Rate limiting =====================

def ipHash() -> str:
    """A keyed hash of the visitor's IP: lets us count attempts per IP without storing it."""
    key = hashlib.sha256(b"login-attempts:" + (current_app.config["SECRET_KEY"] or "").encode()).digest()
    return hmac.new(key, (request.remote_addr or "").encode(), hashlib.sha256).hexdigest()


def recordAttempt(kind: str, username: str | None = None) -> None:
    execute(
        "INSERT INTO login_attempts (kind, username, ip_hash, attempted_at) VALUES (%s, %s, %s, %s)",
        (kind, (username or None) and username[:30].encode("ascii", "ignore").decode(), ipHash(), utcNow()),
    )


def countAttempts(kind: str, window: timedelta, username: str | None = None, byIp: bool = False) -> int:
    sql = "SELECT COUNT(*) AS n FROM login_attempts WHERE kind = %s AND attempted_at >= %s"
    params: list[Any] = [kind, utcNow() - window]
    if username is not None:
        sql += " AND username = %s"
        params.append(username[:30].encode("ascii", "ignore").decode())
    if byIp:
        sql += " AND ip_hash = %s"
        params.append(ipHash())
    return queryCount(sql, tuple(params))


def purgeOldAttempts() -> None:
    execute("DELETE FROM login_attempts WHERE attempted_at < %s", (utcNow() - ATTEMPTS_KEPT,))


def loginBlocked(username: str) -> bool:
    return (countAttempts("login", LOGIN_WINDOW, username=username) >= LOGIN_FAILS_PER_USERNAME
            or countAttempts("login", LOGIN_WINDOW, byIp=True) >= LOGIN_FAILS_PER_IP)


# ===================== Validation =====================

def usernameProblem(username: str) -> str | None:
    if not USERNAME_PATTERN.fullmatch(username):
        return "Usernames are 3–30 characters: letters a–z, numbers, and _ . - only."
    if username in RESERVED_USERNAMES:
        return "That username isn't available. Please pick another one."
    return None


def emailProblem(email: str) -> str | None:
    """None if the (optional) email is fine. An empty email is fine."""
    if not email:
        return None
    if len(email) > EMAIL_MAX:
        return f"Your email can be at most {EMAIL_MAX} characters."
    if not EMAIL_PATTERN.fullmatch(email):
        return "That doesn't look like an email address. Check it, or leave it empty."
    return None


def passwordProblem(username: str, password: str, repeat: str) -> str | None:
    if len(password) < PASSWORD_MIN:
        return f"Your password needs at least {PASSWORD_MIN} characters."
    if len(password) > PASSWORD_MAX:
        return f"Your password can be at most {PASSWORD_MAX} characters."
    if password.lower() in COMMON_PASSWORDS or len(set(password)) < 4:
        return "That password is too easy to guess. Please pick another one."
    if username and username in password.lower():
        return "Your password can't contain your username."
    if password != repeat:
        return "The two passwords don't match."
    return None


def checkPassword(userRow: Row | None, password: str) -> bool:
    """True if the password is right. Takes the same time whether or not the user exists."""
    if len(password) > PASSWORD_MAX:
        password = password[:PASSWORD_MAX]
    ok = check_password_hash(userRow["password_hash"] if userRow else DUMMY_HASH, password)
    return bool(userRow) and ok


# ===================== Pages =====================

@bp.route("/register", methods=["GET", "POST"])
def register() -> ResponseReturnValue:
    if g.user:
        return redirect(url_for("index"))
    error: str | None = None
    username, email = "", ""
    if request.method == "POST":
        username = normalizeUsername(request.form.get("username", ""))
        email = (request.form.get("email", "") or "").strip()
        password = request.form.get("password", "")
        repeat = request.form.get("password2", "")
        purgeOldAttempts()
        if countAttempts("register", SIGNUP_WINDOW, byIp=True) >= SIGNUPS_PER_IP:
            error = "Too many new accounts from your network. Please try again in an hour."
        else:
            error = (usernameProblem(username) or emailProblem(email)
                     or passwordProblem(username, password, repeat))
        if error is None:
            try:
                newId, _ = execute(
                    "INSERT INTO users (username, email, password_hash, created_at) VALUES (%s, %s, %s, %s)",
                    (username, email or None, generate_password_hash(password), utcNow()),
                )
            except pymysql.err.IntegrityError:
                error = "That username is taken. Please pick another one."
            else:
                recordAttempt("register")
                startSession(userForSession(newId))
                flash("Willkommen! Your account is ready.", "good")
                return redirect(url_for("index"))
    return render_template("register.html", error=error, username=username, email=email,
                           emailMax=EMAIL_MAX, passwordMin=PASSWORD_MIN, passwordMax=PASSWORD_MAX), (400 if error else 200)


@bp.route("/login", methods=["GET", "POST"])
def login() -> ResponseReturnValue:
    if g.user:
        return redirect(url_for("index"))
    error: str | None = None
    username = ""
    if request.method == "POST":
        username = normalizeUsername(request.form.get("username", ""))
        password = request.form.get("password", "")
        purgeOldAttempts()
        if loginBlocked(username):
            error = "Too many failed attempts. Please wait 15 minutes and try again."
        else:
            row: Row | None = None
            if USERNAME_PATTERN.fullmatch(username):
                row = queryOne("SELECT id, username, password_hash, session_version "
                                "FROM users WHERE username = %s", (username,))
            if checkPassword(row, password) and row is not None:  # checked first: same time either way
                execute("DELETE FROM login_attempts WHERE kind = 'login' AND username = %s", (username,))
                startSession(row)
                return redirect(url_for("index"))
            recordAttempt("login", username)
            error = "Wrong username or password."
    return render_template("login.html", error=error, username=username), (400 if error else 200)


@bp.route("/logout", methods=["POST"])
def logout() -> ResponseReturnValue:
    session.clear()
    return redirect(url_for("index"))


# ===================== Konto (account) actions, on the Einstellungen page =====================

def verifyCurrentPassword(password: str) -> bool:
    """Check the logged-in user's password, with the same rate limit as logging in."""
    username = g.user["username"]
    if loginBlocked(username):
        flash("Too many wrong passwords. Please wait 15 minutes and try again.", "bad")
        return False
    row = queryOne("SELECT password_hash FROM users WHERE id = %s", (g.user["id"],))
    if not checkPassword(row, password):
        recordAttempt("login", username)
        flash("Your current password is wrong.", "bad")
        return False
    return True


@bp.route("/account/password", methods=["POST"])
@loginRequired
def changePassword() -> ResponseReturnValue:
    if verifyCurrentPassword(request.form.get("current", "")):
        new, repeat = request.form.get("password", ""), request.form.get("password2", "")
        problem = passwordProblem(g.user["username"], new, repeat)
        if problem is None and new == request.form.get("current", ""):
            problem = "Your new password is the same as your current one."
        if problem:
            flash(problem, "bad")
        else:
            execute("UPDATE users SET password_hash = %s, session_version = session_version + 1 WHERE id = %s",
                    (generate_password_hash(new), g.user["id"]))
            startSession(userForSession(g.user["id"]))  # this device stays logged in, every other one is logged out
            flash("Password changed. You've been logged out on every other device.", "good")
    return redirect(url_for("settings") + "#konto")


@bp.route("/account/logout-everywhere", methods=["POST"])
@loginRequired
def logoutEverywhere() -> ResponseReturnValue:
    """Log out every other device (e.g. a lost phone, a shared computer), keeping this one.
    Login cookies carry the session_version, so +1 makes every older cookie worthless."""
    execute("UPDATE users SET session_version = session_version + 1 WHERE id = %s", (g.user["id"],))
    startSession(userForSession(g.user["id"]))
    flash("You've been logged out on every other device.", "good")
    return redirect(url_for("settings") + "#konto")


@bp.route("/account/email", methods=["POST"])
@loginRequired
def changeEmail() -> ResponseReturnValue:
    """Add, change or remove (empty field) your email. Needs your password, because a
    password reset by email would one day let whoever has the email into the account."""
    if verifyCurrentPassword(request.form.get("current", "")):
        email: str = (request.form.get("email", "") or "").strip()
        problem: str | None = emailProblem(email)
        if problem:
            flash(problem, "bad")
        elif email == (g.user["email"] or ""):
            flash("That's already your email.", "good")
        else:
            execute("UPDATE users SET email = %s WHERE id = %s", (email or None, g.user["id"]))
            flash("Email saved." if email else "Email removed.", "good")
    return redirect(url_for("settings") + "#konto")


@bp.route("/account/export")
@loginRequired
def exportData() -> ResponseReturnValue:
    """Everything stored about you, as a JSON download."""
    uid: int = g.user["id"]
    user: Row = g.user  # loadUser selected username, email and created_at
    data: dict[str, Any] = {
        "account": {"username": user["username"], "email": user["email"],
                    "created_at_utc": str(user["created_at"])},
        "settings": {r["name"]: r["value"] for r in
                     query("SELECT name, value FROM user_settings WHERE user_id = %s", (uid,))},
        "progress": query("SELECT quiz, card_id, confidence FROM user_progress WHERE user_id = %s "
                          "ORDER BY quiz, card_id", (uid,)),
        "answers": [{"quiz": r["quiz"], "card_id": r["card_id"], "correct": bool(r["correct"]),
                     "answered_at_utc": str(r["answered_at"])}
                    for r in query("SELECT quiz, card_id, correct, answered_at FROM answers "
                                   "WHERE user_id = %s ORDER BY answered_at, id", (uid,))],
    }
    return Response(
        json.dumps(data, ensure_ascii=False, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=deutschpants-my-data.json",
                 "Cache-Control": "no-store"},
    )


@bp.route("/account/delete", methods=["POST"])
@loginRequired
def deleteAccount() -> ResponseReturnValue:
    """Delete the account and everything linked to it (progress, answers, settings)."""
    if not verifyCurrentPassword(request.form.get("current", "")):
        return redirect(url_for("settings") + "#konto")
    execute("DELETE FROM users WHERE id = %s", (g.user["id"],))
    execute("DELETE FROM login_attempts WHERE username = %s", (g.user["username"],))
    session.clear()
    flash("Your account and all its data have been deleted.", "good")
    return redirect(url_for("index"))
