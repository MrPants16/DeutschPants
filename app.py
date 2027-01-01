import hashlib, os, random, re, deepl
from difflib import SequenceMatcher
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, NotRequired, TypedDict
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

from flask import (Flask, Response, g, has_request_context, jsonify, redirect, render_template, request,
                   session, url_for)
from flask.sessions import SecureCookieSessionInterface
from flask.typing import ResponseReturnValue
from werkzeug.middleware.proxy_fix import ProxyFix

from db import Row, execute, initDb, initApp, query, queryCount, queryOne
import german

load_dotenv()
initDb()

import accounts  # noqa: E402  (needs the tables from initDb)
import seo  # noqa: E402
from accounts import currentUserId  # noqa: E402

# The login cookie's Secure flag ("only send over https"), from SESSION_COOKIE_SECURE in .env:
#   unset / "auto" -> Secure when the visit came over https, not over plain http. You stay
#                     logged in either way (e.g. http://192.168.x.x at home), and on the
#                     https site the cookie is never sent unencrypted. Behind a reverse proxy
#                     that does the https, set TRUSTED_PROXIES too, or every visit looks like http.
#   "1"            -> always Secure: logging in over plain http doesn't work at all
#                     (except http://localhost, which browsers treat as secure).
#   "0"            -> never Secure.
SECURE_COOKIE_MODE: str = {"1": "always", "0": "never"}.get(os.getenv("SESSION_COOKIE_SECURE", "auto"), "auto")


class LoginCookieInterface(SecureCookieSessionInterface):
    """Flask's normal signed-cookie sessions, with the Secure flag decided per request."""

    def get_cookie_secure(self, app: Flask) -> bool:
        if SECURE_COOKIE_MODE == "auto":
            return has_request_context() and request.is_secure
        return SECURE_COOKIE_MODE == "always"


app = Flask(__name__)
app.session_interface = LoginCookieInterface()
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY"),
    # Own cookie name: cookies are shared by every site on the same host (whatever the port),
    # so another Flask app on the same server would overwrite the default "session" cookie
    # and log you out.
    SESSION_COOKIE_NAME="deutschpants_login",
    SESSION_COOKIE_HTTPONLY=True,      # page scripts can't read the login cookie
    SESSION_COOKIE_SAMESITE="Lax",     # other sites can't send it along with their requests
    # Stay logged in for 30 days after your LAST visit: every visit renews the cookie
    # (SESSION_REFRESH_EACH_REQUEST, Flask's default), so as long as you come back within
    # 30 days you're never logged out.
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    SESSION_REFRESH_EACH_REQUEST=True,
    MAX_CONTENT_LENGTH=64 * 1024,      # no request here needs more than this
)
# The login cookie is signed with SECRET_KEY. Without one, nobody can log in; if it changes
# (e.g. a new random one at every start), everyone is logged out. Keep one fixed value in .env.
if not app.config["SECRET_KEY"]:
    raise RuntimeError("SECRET_KEY is missing from .env. Make one with: "
                       "python -c \"import secrets; print(secrets.token_urlsafe(48))\"")
if len(app.config["SECRET_KEY"]) < 32:
    app.logger.warning("SECRET_KEY is short: use 32+ random characters, e.g. python -c \"import secrets; print(secrets.token_urlsafe(48))\"")
app.register_blueprint(accounts.bp)
app.register_blueprint(seo.bp)  # sitemap.xml, robots.txt, manifest, <head> tags
initApp(app)  # one database connection per request (db.py)

# Behind a reverse proxy (nginx, Caddy, Traefik, a Cloudflare tunnel ...) every request seems to
# come from the proxy, so all visitors would share one IP for the login/sign-up/DeepL limits.
# Set TRUSTED_PROXIES=1 in .env (the number of proxies in front of the app) to use the real
# visitor IP from X-Forwarded-For. Leave it unset when nothing sits in front: then that
# header could be faked by anyone.
TRUSTED_PROXIES: int = int(os.getenv("TRUSTED_PROXIES", "0") or 0)
if TRUSTED_PROXIES > 0:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=TRUSTED_PROXIES, x_proto=TRUSTED_PROXIES,  # type: ignore
                            x_host=TRUSTED_PROXIES)

# Content-Security-Policy: only this site's own files may load, nothing can be framed,
# and forms can only post here. Scripts must be .js files from this site: inline scripts
# and onclick="..." are blocked, so even if someone managed to slip HTML into a page, it
# couldn't run JavaScript. (Buttons use data-action="..." instead, see base.js.)
# Inline styles (style="...") are still allowed; they can't run code.
CONTENT_SECURITY_POLICY: str = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])


@app.after_request
def securityHeaders(response: Response) -> Response:
    """Headers that make the browser stricter: no framing (clickjacking), no MIME sniffing,
    no full URLs sent to other sites, no camera/mic/location. Pages for a logged-in user
    aren't stored in the browser cache, so the next person on a shared computer can't
    open them with the Back button."""
    headers = response.headers
    headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("Referrer-Policy", "same-origin")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    if request.is_secure and SECURE_COOKIE_MODE != "never":  # browsers only accept it over https anyway
        headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if g.get("user") and request.endpoint != "static":
        headers["Cache-Control"] = "no-store"
    return response


@app.route("/favicon.ico")
def favicon() -> Response:
    """Some browsers ask for /favicon.ico whatever the page says: send them the SVG icon."""
    return redirect(url_for("static", filename="favicon.svg"), code=301)  # type: ignore


# Errors: the quiz scripts read JSON, so /api/ errors are JSON with a readable message
# (an HTML error page would just make the script fail silently). Pages get a normal page.
API_ERROR_MESSAGES: dict[int, str] = {
    404: "Not found.",
    405: "That isn't allowed here.",
    413: "That's too much text.",
    500: "Something went wrong on the server. Please try again.",
}


@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
@app.errorhandler(500)
def errorPage(error: Exception) -> tuple[Response | str, int]:
    code: int = getattr(error, "code", 500) or 500
    if request.path.startswith("/api/"):
        return jsonify({"error": API_ERROR_MESSAGES.get(code, "Something went wrong.")}), code
    if code == 404:
        return render_template("not_found.html"), 404
    # Anything else: a plain page that doesn't need the database (which may be what failed)
    return (f"<!DOCTYPE html><title>DeutschPants</title><p>{API_ERROR_MESSAGES.get(code, 'Something went wrong.')}"
            f" <a href=\"/\">Startseite</a></p>"), code
client = deepl.DeepLClient(os.getenv("DEEPL_KEY")) # type: ignore


@app.url_defaults
def addStaticVersion(endpoint: str, values: dict[str, Any]) -> None:
    """Cache-busting: url_for('static', ...) gets ?v=<file's last-modified time>,
    so after a CSS/JS file changes, browsers fetch the new one instead of a cached copy."""
    if endpoint == "static" and "filename" in values:
        try:
            values["v"] = int(os.stat(os.path.join(app.static_folder, values["filename"])).st_mtime) # type: ignore
        except OSError:
            pass

CONFIDENCE_CHANGES = {
    1: -0.1,
    2: -0.05,
    3: 0.0,
    4: 0.05,
    5: 0.1,
}

MIN_CONFIDENCE = 0.05
MAX_CONFIDENCE = 0.99

# Daily confidence decay: once a day, every confidence above DECAY_THRESHOLD
# drops by DECAY_AMOUNT, so well-known cards slowly start showing up again.
DECAY_THRESHOLD = 0.85
DECAY_AMOUNT = 0.02
DECAY_MAX_CATCHUP_DAYS = 30  # if the server was off for days, catch up at most this many
# (the decay can be switched on/off on the Einstellungen page)

# Your time zone: decides when a new day starts for the daily goal, streak and progress page
TIMEZONE = ZoneInfo("America/Edmonton")

# Heute lernen: how many cards one daily session has, and how far back "mistakes" look
DAILY_SESSION_SIZE = 10
MISTAKES_DAYS = 7

LEVELS = ("A1", "A2", "B1", "B2")  # also in migrations.py (the level columns)

# Settings each account can change on the Einstellungen page (stored in user_settings).
# Guests always get these defaults, so they see every level (new levels included).
SETTING_DEFAULTS = {
    "decay_enabled": "1",           # "1" = on, "0" = off
    "levels": ",".join(LEVELS),     # which levels the quizzes draw from
    "daily_goal": "20",             # answers a day that count towards the streak
}

DEFAULT_CONFIDENCE = 0.5  # a card you've never answered


def getSetting(name: str) -> str:
    userId = currentUserId()
    if userId is not None:
        row = queryOne("SELECT value FROM user_settings WHERE user_id = %s AND name = %s", (userId, name))
        if row:
            return str(row["value"])
    return SETTING_DEFAULTS[name]


def setSetting(name: str, value: str) -> None:
    """Save a setting for the logged-in user (guests can't save settings)."""
    userId = currentUserId()
    if userId is None:
        raise PermissionError("guests can't change settings")
    execute(
        "INSERT INTO user_settings (user_id, name, value) VALUES (%s, %s, %s) "
        "ON DUPLICATE KEY UPDATE value = %s",
        (userId, name, value, value),
    )


def activeLevels() -> list[str]:
    """Levels the quizzes draw from (all of them if the setting is empty or broken)."""
    chosen = [lvl for lvl in getSetting("levels").split(",") if lvl in LEVELS]
    return chosen or list(LEVELS)


def levelWhere(prefix: str = "") -> str:
    """SQL condition for the chosen levels, e.g. "t.level IN ('A1', 'A2')".
    Safe to put straight into SQL: only values from LEVELS can get in."""
    return f"{prefix}level IN (" + ", ".join(f"'{lvl}'" for lvl in activeLevels()) + ")"


def dailyGoal() -> int:
    try:
        return max(1, int(getSetting("daily_goal")))
    except ValueError:
        return int(SETTING_DEFAULTS["daily_goal"])

DER_CORRECT_RATING = 4
DER_WRONG_RATING = 2

VERB_CORRECT_RATING = 4
VERB_WRONG_RATING = 2

TRANSLATE_CORRECT_RATING = 4
TRANSLATE_WRONG_RATING = 1

# Satzbau (word order), Hören (listening), Plural and Fälle (cases) quizzes
ORDER_CORRECT_RATING = 4
ORDER_WRONG_RATING = 2

LISTEN_CORRECT_RATING = 4
LISTEN_WRONG_RATING = 2

PLURAL_CORRECT_RATING = 4
PLURAL_WRONG_RATING = 2
COLORS_CORRECT_RATING = 4  # Farben
COLORS_WRONG_RATING = 2
ANIMALS_CORRECT_RATING = 4  # Tiere
ANIMALS_WRONG_RATING = 2

CASE_CORRECT_RATING = 4
CASE_WRONG_RATING = 2

PERSON_ENDINGS = {
    "ich": "e",
    "du": "st",
    "er/sie/es": "t",
    "wir": "en",
    "ihr": "t",
    "sie/Sie": "en",
}


def conjugate(infinitive: str, person: str) -> str:
    """Present tense of a regular -en verb, e.g. conjugate("machen", "du") -> "machst".

    Quirks from the cheat sheet:
      - stem ends in -t or -d (arbeiten, finden): extra e before -st and -t
      - stem ends in -s, -ß or -z (heißen, tanzen): du drops the s (du heißt)
    """
    stem = infinitive[:-2]  # drop -en
    ending = PERSON_ENDINGS[person]

    if stem.endswith(("t", "d")) and ending in ("st", "t"):
        ending = "e" + ending
    elif stem.endswith(("s", "ß", "z")) and ending == "st":
        ending = "t"

    return stem + ending


def pickWeighted(rows: list[Row], excludeId: int | None = None) -> Row | None:
    """Pick one row at random, weighted so low-confidence rows come up more.

    Each row's weight is (1 - confidence): a row at 0.05 has weight 0.95,
    a row at 0.95 has weight 0.05, so it's ~19x rarer but still shows up.
    excludeId skips that row (so the same card doesn't show twice in a row).
    """
    if excludeId is not None and len(rows) > 1:
        rows = [r for r in rows if r["id"] != excludeId]

    if not rows:
        return None

    weights = [1 - r["confidence"] for r in rows]
    return random.choices(rows, weights=weights, k=1)[0]


# Every quiz. The key is what user_progress.quiz and answers.quiz store; "table" is
# where its cards live (table names can't be SQL parameters, so only these get in).
# "fields" are the columns needed to show a card as text; "where"/"keep" match what
# each quiz itself skips. Used by the quizzes, Heute lernen, Fortschritt and Alle Wörter.
class QuizInfo(TypedDict):
    title: str
    endpoint: str
    table: NotRequired[str]
    fields: NotRequired[str]
    where: NotRequired[str]
    keep: NotRequired[Callable[[Row], bool]]


QUIZZES: dict[str, QuizInfo] = {
    "sentences": {"title": "Sätze", "endpoint": "quizSentences", "table": "words", "fields": "german"},
    "translate": {"title": "Übersetzen", "endpoint": "quizTranslate", "table": "words", "fields": "german"},
    "order": {"title": "Satzbau", "endpoint": "quizOrder", "table": "words", "fields": "german",
              "keep": lambda r: len(splitTiles(r["german"])) >= 3},
    "listen": {"title": "Hören", "endpoint": "quizListen", "table": "words", "fields": "german"},
    "der": {"title": "Genus", "endpoint": "quizDer", "table": "der", "fields": "word, article"},
    "nouns": {"title": "Vokabeln", "endpoint": "quizNouns", "table": "der", "fields": "word, article"},
    "plural": {"title": "Plural", "endpoint": "quizPlural", "table": "der", "fields": "word, article",
               "where": "t.plural <> ''"},
    "cases": {"title": "Fälle", "endpoint": "quizCases", "table": "der", "fields": "word, article",
              "keep": lambda r: r["word"] not in german.WEAK_NOUNS},
    "verbs": {"title": "Verben", "endpoint": "quizVerbs", "table": "verbs", "fields": "infinitive"},
    "which_case": {"title": "Welcher Fall?", "endpoint": "quizWhichCase", "table": "case_sentences",
                   "fields": "sentence"},
    "colors": {"title": "Farben", "endpoint": "quizColors", "table": "colors", "fields": "german"},
    "animals": {"title": "Tiere", "endpoint": "quizAnimals", "table": "animals", "fields": "word, article"},
    "numbers": {"title": "Zahlen & Uhrzeit", "endpoint": "quizNumbers"},  # random cards, nothing stored
}


_decayCheckedOn = None  # date this process last checked, so the DB is only asked once a day


def applyDailyDecay() -> int:
    """Run the daily decay if it hasn't run yet today (UTC). Missed days are caught up
    one day at a time (up to DECAY_MAX_CATCHUP_DAYS). Returns how many days were applied.

    The last run date lives in the app_state table, and claiming a run is a single
    UPDATE ... WHERE value = <old date>, so with several gunicorn workers only one
    of them actually applies it."""
    global _decayCheckedOn
    today = datetime.now(timezone.utc).date()
    if _decayCheckedOn == today:
        return 0

    # First ever run: just record today, nothing to decay yet
    execute("INSERT IGNORE INTO app_state (name, value) VALUES ('last_decay', %s)", (today.isoformat(),))
    lastRow = queryOne("SELECT value FROM app_state WHERE name = 'last_decay'")
    last: str = lastRow["value"] if lastRow else today.isoformat()
    days = (today - date.fromisoformat(last)).days

    applied = 0
    if days > 0:
        _, claimed = execute(
            "UPDATE app_state SET value = %s WHERE name = 'last_decay' AND value = %s",
            (today.isoformat(), last),
        )
        # Users who switched the decay off are skipped. The date moves on for everyone,
        # so switching it back on later doesn't suddenly apply all the days it was off.
        if claimed:
            for _ in range(min(days, DECAY_MAX_CATCHUP_DAYS)):
                execute(
                    "UPDATE user_progress SET confidence = ROUND(confidence - %s, 2) "
                    "WHERE confidence > %s AND user_id NOT IN "
                    "(SELECT user_id FROM user_settings WHERE name = 'decay_enabled' AND value = '0')",
                    (DECAY_AMOUNT, DECAY_THRESHOLD),
                )
                applied += 1
            purgeDeeplTables()  # the once-a-day clean-up rides along with the decay

    _decayCheckedOn = today
    return applied


@app.before_request
def runDailyDecay() -> None:
    """Check the daily decay on the first page/API request each day (not for CSS/JS)."""
    if request.endpoint == "static":
        return
    try:
        applyDailyDecay()
    except Exception as e:  # never let the decay break the site
        app.logger.warning("confidence decay failed: %s", e)


def clampConfidence(value: float) -> float:
    return round(min(MAX_CONFIDENCE, max(MIN_CONFIDENCE, value)), 2)


def changeConfidence(quiz: str, cardId: int, rating: int) -> float | None:
    """Apply CONFIDENCE_CHANGES[rating] to the logged-in user's confidence for one card,
    clamped to MIN/MAX_CONFIDENCE. Returns the new confidence, or None if the card doesn't
    exist. Guests get answers checked, but nothing is saved (always DEFAULT_CONFIDENCE)."""
    table = QUIZZES[quiz]["table"]
    if queryOne(f"SELECT id FROM {table} WHERE id = %s", (cardId,)) is None:
        return None
    userId = currentUserId()
    if userId is None:
        return DEFAULT_CONFIDENCE

    delta = CONFIDENCE_CHANGES[rating]
    # First answer: a new row starting from the default. Later answers: change the saved
    # value in the same statement, so two quick answers can't overwrite each other.
    execute(
        "INSERT INTO user_progress (user_id, quiz, card_id, confidence) VALUES (%s, %s, %s, %s) "
        "ON DUPLICATE KEY UPDATE confidence = ROUND(LEAST(%s, GREATEST(%s, confidence + %s)), 2)",
        (userId, quiz, cardId, clampConfidence(DEFAULT_CONFIDENCE + delta),
         MAX_CONFIDENCE, MIN_CONFIDENCE, delta),
    )
    row = queryOne("SELECT confidence FROM user_progress WHERE user_id = %s AND quiz = %s AND card_id = %s",
                    (userId, quiz, cardId))
    return float(row["confidence"]) if row else None


def cardRows(quiz: str, fields: str, extraWhere: str = "", onlyId: int | None = None, allLevels: bool = False) -> list[Row]:
    """Cards a quiz can pick from, each with the logged-in user's confidence for that
    quiz (DEFAULT_CONFIDENCE if never answered, and always for guests).
    `fields` are columns of the quiz's table as t.<column>. Only the chosen levels,
    unless allLevels; or just one card when onlyId is given (Heute lernen asks for a
    specific card, whatever its level)."""
    table = QUIZZES[quiz]["table"]
    sql = (f"SELECT {fields}, COALESCE(p.confidence, %s) AS confidence FROM {table} t "
           "LEFT JOIN user_progress p ON p.user_id = %s AND p.quiz = %s AND p.card_id = t.id")
    params = [DEFAULT_CONFIDENCE, currentUserId(), quiz]  # user NULL (guest) matches no rows
    conditions = [extraWhere] if extraWhere else []
    if onlyId is not None:
        conditions.append("t.id = %s")
        params.append(onlyId)
    elif not allLevels:
        conditions.append(levelWhere("t."))
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    return query(sql, tuple(params))


def choose(rows: list[Row], excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """The specific card if onlyId was asked for, otherwise a weighted random one."""
    if onlyId is not None:
        return rows[0] if rows else None
    return pickWeighted(rows, excludeId)


def utcNow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def logAnswer(quiz: str, cardId: int | None, correct: bool) -> None:
    """Record an answer in the answers table (for progress, streaks and mistakes).
    Guests' answers aren't recorded. A logging problem never breaks the quiz itself."""
    userId = currentUserId()
    if userId is None:
        return
    try:
        execute(
            "INSERT INTO answers (user_id, quiz, card_id, correct, answered_at) VALUES (%s, %s, %s, %s, %s)",
            (userId, quiz, cardId, int(bool(correct)), utcNow()),
        )
    except Exception as e:
        app.logger.warning("could not log answer: %s", e)


def getWords(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Pick the next Sätze card, weighted by your confidence."""
    words = cardRows("sentences", "t.id, t.english, t.german, t.level", onlyId=onlyId)
    return choose(words, excludeId, onlyId)


def getDer(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Pick the next der/die/das card (weighted by confidence).
    The article is left out so the answer isn't sent to the browser early."""
    nouns = cardRows("der", "t.id, t.word, t.level", onlyId=onlyId)
    return choose(nouns, excludeId, onlyId)


def getVerb(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Pick the next verb card (weighted by confidence) with a random person.
    The conjugated answer and English are left out until the user answers."""
    verbs = cardRows("verbs", "t.id, t.infinitive, t.level", onlyId=onlyId)
    verb = choose(verbs, excludeId, onlyId)
    if verb is not None:
        verb["person"] = random.choice(list(PERSON_ENDINGS))
    return verb

# ===================== DeepL: limits and saved translations =====================
# Every DeepL call uses up characters from your DeepL plan, so:
#   - each account (or, for guests, each IP) can send DEEPL_CHARS_PER_DAY characters a day,
#   - everyone together can send DEEPL_CHARS_PER_DAY_SITE (set it under your plan's limit),
#   - quiz checks save DeepL's answers in translation_cache, so the same text
#     (a card's English, a common answer) is only ever sent once. Only a hash of the text
#     is stored as the key, and nothing links it to a user. The Übersetzer page isn't
#     cached: that's whatever people type, and it's rarely the same twice.
DEEPL_CHARS_PER_DAY = 20_000
DEEPL_CHARS_PER_DAY_SITE = 200_000
DEEPL_USAGE_KEPT = timedelta(days=2)      # usage rows are only needed for the last 24 hours
TRANSLATION_CACHE_KEPT = timedelta(days=180)
CHECK_ANSWER_MAX_CHARS = 300              # longest answer a quiz check sends to DeepL

DEEPL_LIMIT_MESSAGE = "You've reached today's translation limit. Please try again tomorrow."
DEEPL_FAILED_MESSAGE = "Translation isn't working right now. Please try again in a few minutes."


class DeepLLimitReached(Exception):
    """This user/IP (or the whole site) has used up today's DeepL characters."""


def deeplCharsUsed() -> tuple[int, int]:
    """Characters sent to DeepL in the last 24 hours: (by you, by everyone).
    "You" is your account, or your (hashed) IP for guests."""
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=24)
    userId = currentUserId()
    if userId is not None:
        mine = queryCount("SELECT COALESCE(SUM(chars), 0) AS n FROM deepl_usage "
                          "WHERE used_at >= %s AND user_id = %s", (since, userId))
    else:
        mine = queryCount("SELECT COALESCE(SUM(chars), 0) AS n FROM deepl_usage "
                          "WHERE used_at >= %s AND user_id IS NULL AND ip_hash = %s", (since, accounts.ipHash()))
    everyone = queryCount("SELECT COALESCE(SUM(chars), 0) AS n FROM deepl_usage WHERE used_at >= %s", (since,))
    return mine, everyone


def checkDeeplBudget(chars: int) -> None:
    """Raise DeepLLimitReached if sending `chars` more characters would go over a limit."""
    mine, everyone = deeplCharsUsed()
    if mine + chars > DEEPL_CHARS_PER_DAY or everyone + chars > DEEPL_CHARS_PER_DAY_SITE:
        raise DeepLLimitReached()


def recordDeeplUsage(chars: int) -> None:
    execute("INSERT INTO deepl_usage (user_id, ip_hash, chars, used_at) VALUES (%s, %s, %s, %s)",
            (currentUserId(), accounts.ipHash(), chars, datetime.now(timezone.utc).replace(tzinfo=None)))


def purgeDeeplTables() -> None:
    """Delete usage rows nobody counts any more, and old saved translations (run once a day)."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    execute("DELETE FROM deepl_usage WHERE used_at < %s", (now - DEEPL_USAGE_KEPT,))
    execute("DELETE FROM translation_cache WHERE created_at < %s", (now - TRANSLATION_CACHE_KEPT,))


def translateStr(inputStr: str, toEnglish: bool = False, cache: bool = False) -> str:
    """Translate between English and German. Default is English -> German.
    cache=True: use (and save) the translation_cache, for quiz checks.
    Raises DeepLLimitReached when today's limit is used up, deepl.DeepLException if DeepL fails."""
    text: str = inputStr.strip()
    direction: str = "de-en" if toEnglish else "en-de"
    sourceHash: str = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if cache:
        row = queryOne("SELECT translation FROM translation_cache WHERE direction = %s AND source_hash = %s",
                        (direction, sourceHash))
        if row is not None:
            return str(row["translation"])

    checkDeeplBudget(len(text))
    if toEnglish:
        srcLang = "DE"
        trgLang = "EN-US"
    else:
        srcLang = "EN"  # source languages have no region (EN-US is only valid as a target)
        trgLang = "DE"
    result: str = client.translate_text(text, source_lang=srcLang, target_lang=trgLang).text  # type: ignore
    recordDeeplUsage(len(text))

    if cache:
        execute("INSERT IGNORE INTO translation_cache (direction, source_hash, translation, created_at) "
                "VALUES (%s, %s, %s, %s)",
                (direction, sourceHash, result, datetime.now(timezone.utc).replace(tzinfo=None)))
    return result


# English contractions expanded before comparing, so "I'm" matches "I am"
CONTRACTIONS = {
    "i'm": "i am", "you're": "you are", "we're": "we are", "they're": "they are",
    "it's": "it is", "he's": "he is", "she's": "she is", "that's": "that is",
    "what's": "what is", "where's": "where is", "there's": "there is",
    "don't": "do not", "doesn't": "does not", "didn't": "did not",
    "isn't": "is not", "aren't": "are not", "wasn't": "was not",
    "can't": "cannot", "won't": "will not", "i've": "i have", "i'll": "i will",
}


def normalizeSentence(text: str) -> str:
    """Lowercase, expand contractions, drop punctuation and extra spaces,
    so "Ich habe Hunger." matches "ich habe hunger"."""
    text = text.lower().replace("’", "'")  # curly apostrophe -> straight
    # Drop punctuation but keep apostrophes for now, so "it's." becomes "it's"
    text = "".join(ch for ch in text if ch.isalnum() or ch.isspace() or ch == "'")
    words = [CONTRACTIONS.get(w, w) for w in text.split()]
    return " ".join(words).replace("'", "")


# ===== "Almost right": one more try =====
# A wrong sentence (Übersetzen, Hören, Satzbau) that is at least this close to the answer
# gets one more try before it's marked wrong. The answer isn't shown and nothing is saved yet.
RETRY_SIMILARITY = 0.8


def typedSimilarity(answer: str, expected: str) -> float:
    """How close a typed sentence is, 0..1, letter by letter (so a typo or a wrong
    ending still scores high): "ich mochte einen kafee" vs "ich möchte einen kaffee" = 0.95."""
    return SequenceMatcher(None, normalizeSentence(answer), normalizeSentence(expected)).ratio()


def orderSimilarity(answer: str, expected: str) -> tuple[float, int, int]:
    """Satzbau: (share, words in the right order, words). Every word is on the card already,
    so what counts is the order: one word out of place in five = 4 of 5 = 0.8."""
    given, wanted = normalizeSentence(answer).split(), normalizeSentence(expected).split()
    inOrder = sum(block.size for block in SequenceMatcher(None, given, wanted).get_matching_blocks())
    return (inOrder / len(wanted) if wanted else 0.0), inOrder, len(wanted)


def retryOffered(quiz: str, cardId: int, correct: bool, similarity: float) -> bool:
    """Should this answer get one more try? Only when it's wrong, close enough, and the
    first try at this card. The session remembers the offer, so the next check of the
    same card is always graded (one retry, whatever the browser sends). Any check clears it."""
    key = f"{quiz}:{cardId}"
    hadRetry = session.pop("retry", None) == key
    if correct or hadRetry or similarity < RETRY_SIMILARITY:
        return False
    session["retry"] = key
    return True


def almostResponse(cardId: int, hint: str) -> ResponseReturnValue:
    """The reply for "almost right, try once more": no answer, no confidence change."""
    return jsonify({"id": cardId, "almost": True, "hint": hint})


def getTranslateCard(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Pick the next Übersetzen card from the words table, weighted by your confidence.
    The German is left out so the answer isn't sent to the browser early."""
    words = cardRows("translate", "t.id, t.english, t.level", onlyId=onlyId)
    return choose(words, excludeId, onlyId)


GERMAN_ARTICLES = ("der", "die", "das")
ENGLISH_ARTICLES = ("the", "a", "an")


def stripParens(text: str) -> str:
    """Drop notes in brackets: "friend (female)" -> "friend"."""
    return re.sub(r"\s*\([^)]*\)", "", text).strip()


def normalizeNoun(text: str, articles: tuple) -> str:
    """Compare single words loosely: no brackets, capitals, punctuation or a
    leading article, so "Die Katze." matches "katze" and "The cat" matches "cat"."""
    words = normalizeSentence(stripParens(text)).split()
    if len(words) > 1 and words[0] in articles:
        words = words[1:]
    return " ".join(words)


def getNounCard(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Pick the next Vokabeln card from the der table, weighted by your confidence.
    The German noun is left out so the answer isn't sent to the browser early."""
    nouns = cardRows("nouns", "t.id, t.english, t.level", onlyId=onlyId)
    return choose(nouns, excludeId, onlyId)

def getAverageConfidences() -> dict[str, float | None]:
    """Your average confidence for each quiz (chosen levels only), keyed by the quiz's
    route name. Cards you've never answered count as 0.5. None when there are no cards;
    empty for guests (nothing is saved for them)."""
    averages: dict[str, float | None] = {}
    if currentUserId() is None:
        return averages  # guests: no bars on the home page
    for key, q in QUIZZES.items():
        if "table" not in q:
            continue
        cards = quizCards(key)
        averages[q["endpoint"]] = round(sum(c["confidence"] for c in cards) / len(cards), 2) if cards else None
    return averages


@app.route("/")
def index() -> ResponseReturnValue:
    return render_template("index.html", averages=getAverageConfidences())


def requestedCard() -> int | None:
    """?card=<id> on a quiz page shows that exact card (used by Heute lernen)."""
    return request.args.get("card", type=int)


def renderQuiz(template: str, word: Row | None, **context: Any) -> ResponseReturnValue:
    """Render a quiz page. In a Heute lernen session, a card that no longer exists
    (e.g. it was removed) is skipped instead of showing an empty quiz."""
    if word is None and request.args.get("daily"):
        return redirect(url_for("dailyNext"))
    return render_template(template, word=word, **context)


@app.route("/quizes/sentences")
def quizSentences() -> ResponseReturnValue:
    return renderQuiz("quizes/sentences.html", getWords(onlyId=requestedCard()))


@app.route("/quizes/der")
def quizDer() -> ResponseReturnValue:
    return renderQuiz("quizes/der.html", getDer(onlyId=requestedCard()))


@app.route("/quizes/verbs")
def quizVerbs() -> ResponseReturnValue:
    return renderQuiz("quizes/verbs.html", getVerb(onlyId=requestedCard()), endings=PERSON_ENDINGS)


@app.route("/quizes/nouns")
def quizNouns() -> ResponseReturnValue:
    return renderQuiz("quizes/nouns.html", getNounCard(onlyId=requestedCard()))


@app.route("/quizes/translate")
def quizTranslate() -> ResponseReturnValue:
    return renderQuiz("quizes/translate.html", getTranslateCard(onlyId=requestedCard()))


# Longest text the translator page will send to DeepL in one go (protects the free quota)
TRANSLATOR_MAX_CHARS = 5000


@app.route("/translator")
def translator() -> ResponseReturnValue:
    return render_template("translator.html", maxChars=TRANSLATOR_MAX_CHARS)  # guests see a login prompt


# =====================================================================
# Grammatik: grammar rules, one partial each in templates/partials/grammar/<slug>.html
# =====================================================================

# (slug, title, level), grouped. Add a rule: write its partial, then add a line here.
# Any page can show some of them with the grammarSheet macro (partials/grammar_sheet.html).
GRAMMAR_GROUPS = [
    ("Verben", [
        ("haben_sein", "haben & sein (hat, habt, bist …)", "A1"),
        ("modal_verbs", "Modalverben (können, müssen, wollen …)", "A1"),
        ("separable_verbs", "Trennbare Verben (anrufen → rufe … an)", "A1"),
        ("perfekt_haben_sein", "Perfekt: haben oder sein?", "A1"),
        ("reflexive_verbs", "Reflexive Verben (sich freuen)", "A2"),
        ("praeteritum", "Präteritum (war, hatte, konnte)", "A2"),
        ("verbs_prepositions", "Verben mit Präpositionen (warten auf, denken an)", "B1"),
        ("futur1", "Futur I (ich werde … machen)", "B1"),
        ("plusquamperfekt", "Plusquamperfekt (hatte gemacht, war gegangen)", "B1"),
        ("konjunktiv2", "Konjunktiv II (würde, wäre, hätte)", "B1"),
        ("konjunktiv2_past", "Konjunktiv II Vergangenheit (hätte gemacht, wäre gegangen)", "B2"),
        ("konjunktiv1", "Konjunktiv I: indirekte Rede (er sagt, er sei …)", "B2"),
        ("passive", "Passiv und Alternativen (wird gebaut, lässt sich …)", "B2"),
    ]),
    ("Satzbau", [
        ("word_order", "Das Verb an Position 2", "A1"),
        ("weil_denn", "weil, dass, denn: Wo steht das Verb?", "A2"),
        ("relative_clauses", "Relativsätze (der Mann, der …)", "B1"),
        ("infinitive_zu", "Infinitiv mit zu (um … zu, ohne … zu)", "B1"),
        ("indirect_questions", "Indirekte Fragen (Weißt du, wo …? / ob …)", "B1"),
        ("temporal_clauses", "Zeit-Nebensätze (bevor, nachdem, während, bis)", "B1"),
        ("connectors", "Zweiteilige Konnektoren (sowohl … als auch, je … desto)", "B2"),
        ("participles", "Partizipien als Adjektive (die beschlossenen Maßnahmen)", "B2"),
    ]),
    ("Fälle & Präpositionen", [
        ("prep_cases", "Präpositionen mit Akkusativ oder Dativ", "A1"),
        ("nach_zu", "nach, zu, in, bei: Wohin gehe ich?", "A1"),
        ("im_ins", "im oder ins? (Wo? / Wohin?)", "A2"),
        ("n_declension", "n-Deklination (der Kollege → den Kollegen)", "B1"),
        ("genitive_prepositions", "Präpositionen mit Genitiv (wegen, trotz, angesichts …)", "B2"),
    ]),
    ("Adjektive & Endungen", [
        ("viel_viele", "viel oder viele?", "A1"),
        ("adjective_endings", "Adjektivendungen (alt → alte, alter, altes)", "A2"),
        ("comparison", "Vergleichen (größer als, am besten)", "A2"),
    ]),
    ("Welches Wort?", [
        ("du_sie", "du, ihr oder Sie?", "A1"),
        ("kein_nicht", "kein oder nicht?", "A1"),
        ("kennen_wissen", "kennen oder wissen?", "A1"),
        ("gern_moegen", "gern, mögen, möchten", "A1"),
        ("wenn_wann_als", "wenn, wann oder als?", "A2"),
    ]),
]
GRAMMAR_RULES = {slug: {"slug": slug, "title": title, "level": level}
                 for _, rules in GRAMMAR_GROUPS for slug, title, level in rules}


def sheetRules(slugs: list[str], cardLevel: str | None = None) -> list[dict[str, Any]]:
    """The rules for a grammar_sheet, each marked shown/current.
    With a card level: rules at that level and below are shown, and the ones at exactly
    that level are "current" (opened first). A B2 sentence still uses A1 word order.
    Without one (e.g. no card): the levels picked in Einstellungen."""
    if cardLevel in LEVELS:
        allowed: list[str] = list(LEVELS[:LEVELS.index(cardLevel) + 1])
    else:
        allowed, cardLevel = activeLevels(), None
    return [{**GRAMMAR_RULES[slug], "shown": GRAMMAR_RULES[slug]["level"] in allowed,
             "current": GRAMMAR_RULES[slug]["level"] == cardLevel} for slug in slugs]


@app.context_processor
def grammarRules() -> dict[str, Any]:
    """For the grammarSheet macro: rule titles/levels, and which to show for a card."""
    return {"grammarRules": GRAMMAR_RULES, "sheetRules": sheetRules, "allLevels": LEVELS,
            "userLevels": activeLevels}


@app.route("/grammar")
def grammar() -> ResponseReturnValue:
    groups = [(name, [GRAMMAR_RULES[slug] for slug, _, _ in rules]) for name, rules in GRAMMAR_GROUPS]
    used = {rule["level"] for rule in GRAMMAR_RULES.values()}  # no buttons for levels without rules yet
    levels: list[str] = [lvl for lvl in LEVELS if lvl in used]
    # Logged in: start with the levels from Einstellungen (all of them if none of those have rules yet).
    # Guests: None, so grammar.js uses the filter remembered in their browser.
    profileLevels: list[str] | None = None
    if currentUserId() is not None:
        profileLevels = [lvl for lvl in activeLevels() if lvl in levels] or levels
    return render_template("grammar.html", groups=groups, levels=levels, profileLevels=profileLevels)


@app.route("/api/translator", methods=["POST"])
def apiTranslator() -> ResponseReturnValue:
    """Translate free text with DeepL. JSON: {"text": "...", "direction": "de-en" or "en-de"}
    Only for logged-in users, so nobody can use up the DeepL quota anonymously."""
    if currentUserId() is None:
        return jsonify({"error": "Log in to use the Übersetzer."}), 401
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    direction = data.get("direction")

    if direction not in ("de-en", "en-de"):
        return jsonify({"error": "direction must be de-en or en-de"}), 400
    if not text:
        return jsonify({"error": "type something to translate"}), 400
    if len(text) > TRANSLATOR_MAX_CHARS:
        return jsonify({"error": f"text is too long (max {TRANSLATOR_MAX_CHARS} characters)"}), 400

    try:
        translation = translateStr(text, toEnglish=(direction == "de-en"))
    except DeepLLimitReached:
        return jsonify({"error": DEEPL_LIMIT_MESSAGE}), 429
    except deepl.DeepLException as e:
        app.logger.warning("DeepL failed (translator): %s", e)
        return jsonify({"error": DEEPL_FAILED_MESSAGE}), 502

    return jsonify({"translation": translation, "direction": direction})


# Alle Wörter: one table per content table, with a confidence column per quiz that uses it
WORD_TABLES = [
    ("words", "Sätze (Sentences)", "id, english, german, level",
     ["sentences", "translate", "order", "listen"]),
    ("der", "Nomen (Nouns)", "id, word, article, plural, english, level",
     ["der", "nouns", "plural", "cases"]),
    ("verbs", "Verben (Verbs)", "id, infinitive, english, level", ["verbs"]),
    ("case_sentences", "Welcher Fall? (Case sentences)", "id, sentence, english, grammatical_case, level",
     ["which_case"]),
    ("colors", "Farben (Colours)", "id, german, alternatives, english, hex, level", ["colors"]),
    ("animals", "Tiere (Animals)", "id, word, article, alternatives, english, image, level", ["animals"]),
]


@app.route("/words")
def allWords() -> ResponseReturnValue:
    """Alle Wörter: every card, with your own confidence for each quiz.
    Cards you've never answered show as not practised yet."""
    userId = currentUserId()
    mine = {}
    if userId is not None:
        for r in query("SELECT quiz, card_id, confidence FROM user_progress WHERE user_id = %s", (userId,)):
            mine[(r["quiz"], r["card_id"])] = r["confidence"]
    tables = []
    for table, title, columns, quizzes in WORD_TABLES:
        rows = query(f"SELECT {columns} FROM {table} ORDER BY id")
        for row in rows:
            row["scores"] = [mine.get((quiz, row["id"])) for quiz in quizzes]  # None = never answered
        tables.append({"key": table, "title": title, "rows": rows,
                       "quizzes": [QUIZZES[q]["title"] for q in quizzes]})
    return render_template("words.html", tables=tables, levels=LEVELS, activeLevels=activeLevels(),
                           defaultConfidence=DEFAULT_CONFIDENCE)


@app.route("/api/words/next")
def nextWord() -> ResponseReturnValue:
    """Get the next card. Optional ?exclude=<id> to skip the current one."""
    word = getWords(excludeId=request.args.get("exclude", type=int))
    if word is None:
        return jsonify({"error": "no words yet"}), 404
    return jsonify(word)


@app.route("/api/words/confidence", methods=["POST"])
def updateConfidence() -> ResponseReturnValue:
    """Sätze quiz: rate a sentence 1-5 to change your confidence for it.
    Expects JSON: {"id": 1, "rating": 4}"""
    data = request.get_json(silent=True) or {}
    wordId = data.get("id")
    rating = data.get("rating")
    if not isinstance(wordId, int):
        return jsonify({"error": "id (integer) is required"}), 400
    if rating not in CONFIDENCE_CHANGES:
        return jsonify({"error": "rating must be an integer from 1 to 5"}), 400
    newConfidence = changeConfidence("sentences", wordId, rating)
    if newConfidence is None:
        return jsonify({"error": f"no word with id {wordId}"}), 404
    logAnswer("sentences", wordId, rating >= 3)  # self-rated: 3-5 counts as knowing it
    return jsonify({"id": wordId, "confidence": newConfidence})

@app.route("/api/verbs/next")
def nextVerb() -> ResponseReturnValue:
    """Get the next verb card. Optional ?exclude=<id> to skip the current verb."""
    verb = getVerb(excludeId=request.args.get("exclude", type=int))
    if verb is None:
        return jsonify({"error": "no verbs yet"}), 404
    return jsonify(verb)

@app.route("/api/verbs/guess", methods=["POST"])
def guessVerb() -> ResponseReturnValue:
    """Check a typed conjugation. Expects JSON: {"id": 1, "person": "du", "answer": "machst"}
    Right raises confidence by CONFIDENCE_CHANGES[VERB_CORRECT_RATING],
    wrong lowers it by CONFIDENCE_CHANGES[VERB_WRONG_RATING]."""
    data = request.get_json(silent=True) or {}
    verbId = data.get("id")
    person = data.get("person")
    answer = (data.get("answer") or "").strip()
    if not isinstance(verbId, int):
        return jsonify({"error": "id (integer) is required"}), 400
    if person not in PERSON_ENDINGS:
        return jsonify({"error": f"person must be one of {list(PERSON_ENDINGS)}"}), 400
    row = queryOne("SELECT infinitive, english FROM verbs WHERE id = %s", (verbId,))
    if row is None:
        return jsonify({"error": f"no verb with id {verbId}"}), 404
    infinitive, english = row["infinitive"], row["english"]
    correctForm = conjugate(infinitive, person)
    # Accept "machst" or "du machst"; ignore capitals and extra spaces
    typed = " ".join(answer.lower().split())
    for pronoun in sorted({p for key in PERSON_ENDINGS for p in key.lower().split("/")}, key=len, reverse=True):
        if typed.startswith(pronoun + " "):
            typed = typed[len(pronoun) + 1:]
            break
    correct = typed == correctForm.lower()
    rating = VERB_CORRECT_RATING if correct else VERB_WRONG_RATING
    newConfidence = changeConfidence("verbs", verbId, rating)
    logAnswer("verbs", verbId, correct)

    return jsonify({
        "id": verbId,
        "correct": correct,
        "answer": correctForm,
        "person": person,
        "infinitive": infinitive,
        "english": english,
        "confidence": newConfidence})


@app.route("/api/translate/next")
def nextTranslate() -> ResponseReturnValue:
    """Get the next translate card. Optional ?exclude=<id> to skip the current one."""
    word = getTranslateCard(excludeId=request.args.get("exclude", type=int))
    if word is None:
        return jsonify({"error": "no sentences yet"}), 404
    return jsonify(word)


@app.route("/api/translate/check", methods=["POST"])
def checkTranslate() -> ResponseReturnValue:
    """Check a German translation of a sentence. Expects JSON: {"id": 1, "answer": "..."}

    Counts as right if, ignoring capitals/punctuation, the answer:
      1. matches the German stored in the table, or
      2. translates back (via DeepL) to the stored English, or
      3. matches DeepL's own German translation of the English.
    Right raises confidence by CONFIDENCE_CHANGES[TRANSLATE_CORRECT_RATING],
    wrong lowers it by CONFIDENCE_CHANGES[TRANSLATE_WRONG_RATING]. A wrong answer that is
    RETRY_SIMILARITY close gets one more try first ({"almost": true, "hint": ...})."""
    data = request.get_json(silent=True) or {}
    wordId = data.get("id")
    answer = (data.get("answer") or "").strip()

    if not isinstance(wordId, int):
        return jsonify({"error": "id (integer) is required"}), 400
    if not answer:
        return jsonify({"error": "answer is required"}), 400
    if len(answer) > CHECK_ANSWER_MAX_CHARS:
        return jsonify({"error": f"Your answer is too long (max {CHECK_ANSWER_MAX_CHARS} characters)."}), 400

    row = queryOne("SELECT english, german FROM words WHERE id = %s", (wordId,))
    if row is None:
        return jsonify({"error": f"no sentence with id {wordId}"}), 404
    english, german = row["english"], row["german"]

    # Exactly the stored German: right, no DeepL call needed
    correct = normalizeSentence(answer) == normalizeSentence(german)
    answerInEnglish = None

    if not correct:
        try:
            # What the user's German means in English (also shown as feedback)
            answerInEnglish = translateStr(answer, toEnglish=True, cache=True)
            correct = (
                # Only if DeepL actually translated it: English typed in comes back
                # unchanged and would otherwise "mean" the right thing
                (normalizeSentence(answerInEnglish) == normalizeSentence(english)
                 and normalizeSentence(answerInEnglish) != normalizeSentence(answer))
                or normalizeSentence(answer) == normalizeSentence(translateStr(english, cache=True))
            )
        # Don't touch confidence if the check itself couldn't run
        except DeepLLimitReached:
            return jsonify({"error": DEEPL_LIMIT_MESSAGE + " Until then only the exact answer is accepted."}), 429
        except deepl.DeepLException as e:
            app.logger.warning("DeepL failed (translate check): %s", e)
            return jsonify({"error": DEEPL_FAILED_MESSAGE}), 502

    similarity = typedSimilarity(answer, german)
    if retryOffered("translate", wordId, correct, similarity):
        return almostResponse(wordId, f"Fast! Your sentence is {int(similarity * 100)}% right. "
                                      "Fix it and check again (one more try).")

    rating = TRANSLATE_CORRECT_RATING if correct else TRANSLATE_WRONG_RATING
    newConfidence = changeConfidence("translate", wordId, rating)
    logAnswer("translate", wordId, correct)

    return jsonify({
        "id": wordId,
        "correct": correct,
        "german": german,  # the stored answer, only revealed after checking
        "answer_display": german,  # what translate.js shows as "Answer: ..."
        "english": english,
        "answer_in_english": answerInEnglish,  # None when it matched without DeepL
        "confidence": newConfidence,
    })


@app.route("/api/nouns/next")
def nextNoun() -> ResponseReturnValue:
    """Get the next Vokabeln card. Optional ?exclude=<id> to skip the current one."""
    noun = getNounCard(excludeId=request.args.get("exclude", type=int))
    if noun is None:
        return jsonify({"error": "no nouns yet"}), 404
    return jsonify(noun)


@app.route("/api/nouns/check", methods=["POST"])
def checkNoun() -> ResponseReturnValue:
    """Check a typed German noun for an English word. Expects JSON: {"id": 1, "answer": "Katze"}

    Counts as right if, ignoring capitals and a leading der/die/das, the answer:
      1. matches the noun stored in the der table (no DeepL call needed), or
      2. translates back (via DeepL) to the stored English, or
      3. matches DeepL's own German translation of the English.
    Right raises your confidence by CONFIDENCE_CHANGES[TRANSLATE_CORRECT_RATING],
    wrong lowers it by CONFIDENCE_CHANGES[TRANSLATE_WRONG_RATING]."""
    data = request.get_json(silent=True) or {}
    nounId = data.get("id")
    answer = (data.get("answer") or "").strip()

    if not isinstance(nounId, int):
        return jsonify({"error": "id (integer) is required"}), 400
    if not answer:
        return jsonify({"error": "answer is required"}), 400
    if len(answer) > CHECK_ANSWER_MAX_CHARS:
        return jsonify({"error": f"Your answer is too long (max {CHECK_ANSWER_MAX_CHARS} characters)."}), 400

    row = queryOne("SELECT word, article, english FROM der WHERE id = %s", (nounId,))
    if row is None:
        return jsonify({"error": f"no noun with id {nounId}"}), 404
    word, article, english = row["word"], row["article"], row["english"]

    typed = normalizeNoun(answer, GERMAN_ARTICLES)
    correct = typed == normalizeNoun(word, GERMAN_ARTICLES)
    answerInEnglish = None

    if not correct:
        try:
            # What the user's word means in English (also shown as feedback)
            answerInEnglish = translateStr(answer, toEnglish=True, cache=True)
            means = normalizeNoun(answerInEnglish, ENGLISH_ARTICLES)
            correct = (
                # Only if DeepL actually translated it: typing the English word
                # ("head") comes back unchanged and would otherwise count
                (means == normalizeNoun(english, ENGLISH_ARTICLES)
                 and means != normalizeNoun(answer, ENGLISH_ARTICLES))
                or typed == normalizeNoun(translateStr(stripParens(english), cache=True), GERMAN_ARTICLES)
            )
        # Don't touch confidence if the check itself couldn't run
        except DeepLLimitReached:
            return jsonify({"error": DEEPL_LIMIT_MESSAGE + " Until then only the exact answer is accepted."}), 429
        except deepl.DeepLException as e:
            app.logger.warning("DeepL failed (noun check): %s", e)
            return jsonify({"error": DEEPL_FAILED_MESSAGE}), 502

    rating = TRANSLATE_CORRECT_RATING if correct else TRANSLATE_WRONG_RATING
    newConfidence = changeConfidence("nouns", nounId, rating)
    logAnswer("nouns", nounId, correct)

    return jsonify({
        "id": nounId,
        "correct": correct,
        "answer_display": f"{article} {word}",  # only revealed after checking
        "english": english,
        "answer_in_english": answerInEnglish,  # None when it matched without DeepL
        "confidence": newConfidence,
    })


@app.route("/api/der/next")
def nextDer() -> ResponseReturnValue:
    """Get the next der/die/das card. Optional ?exclude=<id> to skip the current one."""
    noun = getDer(excludeId=request.args.get("exclude", type=int))
    if noun is None:
        return jsonify({"error": "no der/die/das words yet"}), 404
    return jsonify(noun)

@app.route("/api/der/guess", methods=["POST"])
def guessDer() -> ResponseReturnValue:
    """Check a der/die/das guess. Expects JSON: {"id": 1, "guess": "die"}
    Right raises confidence by CONFIDENCE_CHANGES[DER_CORRECT_RATING],
    wrong lowers it by CONFIDENCE_CHANGES[DER_WRONG_RATING]."""
    data = request.get_json(silent=True) or {}
    nounId = data.get("id")
    guess = (data.get("guess") or "").strip().lower()
    if not isinstance(nounId, int):
        return jsonify({"error": "id (integer) is required"}), 400
    if guess not in ("der", "die", "das"):
        return jsonify({"error": "guess must be der, die or das"}), 400
    row = queryOne("SELECT word, article, english FROM der WHERE id = %s", (nounId,))
    if row is None:
        return jsonify({"error": f"no der/die/das word with id {nounId}"}), 404
    word, article, english = row["word"], row["article"], row["english"]
    correct = guess == article
    rating = DER_CORRECT_RATING if correct else DER_WRONG_RATING
    newConfidence = changeConfidence("der", nounId, rating)
    logAnswer("der", nounId, correct)
    return jsonify({
        "id": nounId,
        "correct": correct,
        "article": article,
        "word": word,
        "english": english,  # only revealed after guessing
        "confidence": newConfidence})

# =====================================================================
# Satzbau, Hören, Plural, Fälle and Zahlen quizzes
# =====================================================================

def splitTiles(sentence: str) -> list[str]:
    """Sentence -> word tiles without punctuation: "Ich habe Hunger." -> [Ich, habe, Hunger]."""
    tiles = [word.strip(".,!?;:") for word in sentence.split()]
    return [t for t in tiles if t]


def getOrderCard(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Satzbau card: the English plus the German words shuffled (sentences of 3+ words only)."""
    rows = cardRows("order", "t.id, t.english, t.german, t.level", onlyId=onlyId)
    rows = [r for r in rows if len(splitTiles(r["german"])) >= 3]
    card = choose(rows, excludeId, onlyId)
    if card is None:
        return None
    tiles = splitTiles(card.pop("german"))
    shuffled = tiles[:]
    for _ in range(20):  # make sure it doesn't come out already in order
        random.shuffle(shuffled)
        if shuffled != tiles:
            break
    card["tiles"] = shuffled
    return card


def getListenCard(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Hören card. The German has to be sent so the browser can read it aloud,
    but the page never shows it as text until you've answered."""
    rows = cardRows("listen", "t.id, t.german, t.level", onlyId=onlyId)
    card = choose(rows, excludeId, onlyId)
    if card is not None:
        card["prompt"] = "Hör zu!"
    return card


def getPluralCard(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Plural card: "die Katze" -> type "die Katzen". Nouns with no plural are skipped."""
    rows = cardRows("plural", "t.id, t.word, t.article, t.level", "t.plural <> ''", onlyId=onlyId)
    card = choose(rows, excludeId, onlyId)
    if card is not None:
        card["prompt"] = f"{card.pop('article')} {card.pop('word')}"
    return card


def getCaseCard(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Fälle card: a noun, a random case and a sentence with a gap for the article."""
    rows = cardRows("cases", "t.id, t.word, t.english, t.level", onlyId=onlyId)
    rows = [r for r in rows if r["word"] not in german.WEAK_NOUNS]
    card = choose(rows, excludeId, onlyId)
    if card is None:
        return None
    case = random.choice(list(german.CASE_SENTENCES))
    sentence, sentenceEn = german.CASE_SENTENCES[case]
    card["case"] = case
    card["sentence"] = sentence.format(noun=card["word"])
    card["sentence_en"] = sentenceEn.format(english=stripParens(card.pop("english")))
    return card


def randomNumberCard() -> dict[str, Any]:
    """Zahlen card: a random number (mostly small) or a clock time on a 5-minute step."""
    if random.random() < 0.35:
        hour, minute = german.randomTime()
        return {"kind": "time", "hour": hour, "minute": minute, "display": f"{hour:02}:{minute:02}"}
    roll = random.random()
    top = 100 if roll < 0.6 else 999 if roll < 0.85 else 9999
    n = random.randint(0, top)
    return {"kind": "number", "value": n, "display": str(n)}


def nextCardResponse(card: Row | None, emptyMessage: str) -> ResponseReturnValue:
    """JSON for a /next API: the card, or a 404 when there's nothing to show."""
    if card is None:
        return jsonify({"error": emptyMessage}), 404
    return jsonify(card)


def readAnswer() -> tuple[int | None, str, dict]:
    """Common JSON input for the check APIs: (id, typed answer, whole body)."""
    data = request.get_json(silent=True) or {}
    cardId = data.get("id")
    return (cardId if isinstance(cardId, int) else None), (data.get("answer") or "").strip(), data


@app.route("/quizes/order")
def quizOrder() -> ResponseReturnValue:
    return renderQuiz("quizes/order.html", getOrderCard(onlyId=requestedCard()))


@app.route("/quizes/listen")
def quizListen() -> ResponseReturnValue:
    return renderQuiz("quizes/listen.html", getListenCard(onlyId=requestedCard()))


@app.route("/quizes/plural")
def quizPlural() -> ResponseReturnValue:
    return renderQuiz("quizes/plural.html", getPluralCard(onlyId=requestedCard()))


@app.route("/quizes/cases")
def quizCases() -> ResponseReturnValue:
    return renderQuiz("quizes/cases.html", getCaseCard(onlyId=requestedCard()), choices=german.CASE_CHOICES,
                      caseArticles=german.CASE_ARTICLES)


@app.route("/quizes/numbers")
def quizNumbers() -> ResponseReturnValue:
    return render_template("quizes/numbers.html", card=randomNumberCard())


@app.route("/api/order/next")
def nextOrder() -> ResponseReturnValue:
    return nextCardResponse(getOrderCard(request.args.get("exclude", type=int)), "no sentences yet")


@app.route("/api/order/check", methods=["POST"])
def checkOrder() -> ResponseReturnValue:
    """Satzbau: is the built sentence in the right order? JSON: {"id": 1, "answer": "Ich habe Hunger"}"""
    cardId, answer, _ = readAnswer()
    if cardId is None or not answer:
        return jsonify({"error": "id and answer are required"}), 400
    row = queryOne("SELECT english, german FROM words WHERE id = %s", (cardId,))
    if row is None:
        return jsonify({"error": f"no sentence with id {cardId}"}), 404

    correct = normalizeSentence(answer) == normalizeSentence(row["german"])
    similarity, inOrder, total = orderSimilarity(answer, row["german"])
    if retryOffered("order", cardId, correct, similarity):
        return almostResponse(cardId, f"Fast! {inOrder} of {total} words are in the right order. "
                                      "Move them and check again (one more try).")
    rating = ORDER_CORRECT_RATING if correct else ORDER_WRONG_RATING
    logAnswer("order", cardId, correct)
    return jsonify({
        "id": cardId,
        "correct": correct,
        "answer_display": row["german"],
        "confidence": changeConfidence("order", cardId, rating),
    })


@app.route("/api/listen/next")
def nextListen() -> ResponseReturnValue:
    return nextCardResponse(getListenCard(request.args.get("exclude", type=int)), "no sentences yet")


@app.route("/api/listen/check", methods=["POST"])
def checkListen() -> ResponseReturnValue:
    """Hören: did you type what you heard? JSON: {"id": 1, "answer": "Ich habe Hunger"}
    Capitals and punctuation don't matter; umlauts do."""
    cardId, answer, _ = readAnswer()
    if cardId is None or not answer:
        return jsonify({"error": "id and answer are required"}), 400
    row = queryOne("SELECT english, german FROM words WHERE id = %s", (cardId,))
    if row is None:
        return jsonify({"error": f"no sentence with id {cardId}"}), 404

    correct = normalizeSentence(answer) == normalizeSentence(row["german"])
    similarity = typedSimilarity(answer, row["german"])
    if retryOffered("listen", cardId, correct, similarity):
        return almostResponse(cardId, f"Fast! What you typed is {int(similarity * 100)}% right. "
                                      "Listen again, fix it and check again (one more try).")
    rating = LISTEN_CORRECT_RATING if correct else LISTEN_WRONG_RATING
    logAnswer("listen", cardId, correct)
    return jsonify({
        "id": cardId,
        "correct": correct,
        "answer_display": row["german"],
        "note": row["english"],
        "confidence": changeConfidence("listen", cardId, rating),
    })


@app.route("/api/plural/next")
def nextPlural() -> ResponseReturnValue:
    return nextCardResponse(getPluralCard(request.args.get("exclude", type=int)), "no nouns with plurals yet")


@app.route("/api/plural/check", methods=["POST"])
def checkPlural() -> ResponseReturnValue:
    """Plural: JSON {"id": 1, "answer": "Katzen"} ("die Katzen" also accepted). Umlauts matter."""
    cardId, answer, _ = readAnswer()
    if cardId is None or not answer:
        return jsonify({"error": "id and answer are required"}), 400
    row = queryOne("SELECT word, plural, english FROM der WHERE id = %s AND plural <> ''", (cardId,))
    if row is None:
        return jsonify({"error": f"no noun with a plural with id {cardId}"}), 404

    correct = normalizeNoun(answer, ("die",)) == normalizeNoun(row["plural"], ("die",))
    rating = PLURAL_CORRECT_RATING if correct else PLURAL_WRONG_RATING
    logAnswer("plural", cardId, correct)
    return jsonify({
        "id": cardId,
        "correct": correct,
        "answer_display": f"die {row['plural']}",
        "note": f"{row['word']} = {row['english']}",
        "confidence": changeConfidence("plural", cardId, rating),
    })


# ----- Farben: a colour on the card, type its German name -----

def getColorCard(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Farben card: just the colour (hex) and a question. The German and English names
    stay on the server until you've answered."""
    rows = cardRows("colors", "t.id, t.hex, t.level", onlyId=onlyId)
    card = choose(rows, excludeId, onlyId)
    if card is not None:
        card["prompt"] = "Welche Farbe ist das?"
    return card


def normalizeColor(text: str) -> str:
    """Compare colour names loosely: capitals, spaces, hyphens and a leading "das" don't
    matter, and ß = ss ("das Weiß" matches "weiss"). Umlauts do matter (grün, not grun)."""
    words = text.lower().split()
    if len(words) > 1 and words[0] == "das":  # das Blau
        words = words[1:]
    return german.normalizeSpoken(" ".join(words))


def shadeBase(name: str) -> str | None:
    """The base colour of a shade: "Hellblau" -> "Blau", "Dunkelgrün" -> "Grün"; None otherwise
    (Dunkelrot is its own A2 colour, but "Rot" is still its base)."""
    for prefix in ("Hell", "Dunkel"):
        if name.startswith(prefix) and len(name) > len(prefix):
            return name[len(prefix):].capitalize()
    return None


@app.route("/quizes/colors")
def quizColors() -> ResponseReturnValue:
    return renderQuiz("quizes/colors.html", getColorCard(onlyId=requestedCard()))


@app.route("/api/colors/next")
def nextColor() -> ResponseReturnValue:
    return nextCardResponse(getColorCard(request.args.get("exclude", type=int)), "no colours yet")


@app.route("/api/colors/check", methods=["POST"])
def checkColor() -> ResponseReturnValue:
    """Farben: JSON {"id": 1, "answer": "Blau"}. The main name or any of the alternatives."""
    cardId, answer, _ = readAnswer()
    if cardId is None or not answer:
        return jsonify({"error": "id and answer are required"}), 400
    row = queryOne("SELECT german, alternatives, english FROM colors WHERE id = %s", (cardId,))
    if row is None:
        return jsonify({"error": f"no colour with id {cardId}"}), 404

    accepted = [row["german"], *(a.strip() for a in row["alternatives"].split(",") if a.strip())]
    correct = normalizeColor(answer) in {normalizeColor(a) for a in accepted}
    # A shade (Hellblau, Dunkelgrün) answered with just its base colour ("Blau"): one more try
    base = shadeBase(row["german"])
    if retryOffered("colors", cardId, correct, 1.0 if base and normalizeColor(answer) == normalizeColor(base) else 0.0):
        return almostResponse(cardId, f"Fast! It's a shade of {base}: lighter (hell-) or darker (dunkel-)? "
                                      "One more try.")
    rating = COLORS_CORRECT_RATING if correct else COLORS_WRONG_RATING
    logAnswer("colors", cardId, correct)
    others = accepted[1:]
    return jsonify({
        "id": cardId,
        "correct": correct,
        "answer_display": row["german"],
        "note": row["english"] + (f" (also: {', '.join(others)})" if others else ""),
        "confidence": changeConfidence("colors", cardId, rating),
    })


# ----- Tiere: a picture of an animal, type its German name -----

def getAnimalCard(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Tiere card: just the picture and a question. The name stays on the server until
    you've answered (the picture files have neutral names, tier-01.svg ...)."""
    rows = cardRows("animals", "t.id, t.image, t.level", onlyId=onlyId)
    card = choose(rows, excludeId, onlyId)
    if card is not None:
        card["prompt"] = "Was ist das?"
    return card


def animalAnswerMatches(answer: str, word: str, article: str) -> bool:
    """ "Hund" and "der Hund" are right for der Hund; "die Hund" isn't (a wrong article is
    wrong). Capitals and punctuation don't matter, umlauts do."""
    given = normalizeSentence(answer).split()
    if given and given[0] in ("der", "die", "das"):
        if given[0] != article:
            return False
        given = given[1:]
    return " ".join(given) == normalizeSentence(word)


@app.route("/quizes/animals")
def quizAnimals() -> ResponseReturnValue:
    return renderQuiz("quizes/animals.html", getAnimalCard(onlyId=requestedCard()))


@app.route("/api/animals/next")
def nextAnimal() -> ResponseReturnValue:
    return nextCardResponse(getAnimalCard(request.args.get("exclude", type=int)), "no animals yet")


@app.route("/api/animals/check", methods=["POST"])
def checkAnimal() -> ResponseReturnValue:
    """Tiere: JSON {"id": 1, "answer": "der Hund"}. The article is optional, but must be
    right if given. Alternatives are stored with their article: "das Kaninchen"."""
    cardId, answer, _ = readAnswer()
    if cardId is None or not answer:
        return jsonify({"error": "id and answer are required"}), 400
    row = queryOne("SELECT word, article, alternatives, english FROM animals WHERE id = %s", (cardId,))
    if row is None:
        return jsonify({"error": f"no animal with id {cardId}"}), 404

    names = [(row["word"], row["article"])]
    for alternative in (a.strip() for a in row["alternatives"].split(",") if a.strip()):
        article, _, word = alternative.partition(" ")
        names.append((word, article))
    correct = any(animalAnswerMatches(answer, word, article) for word, article in names)
    rating = ANIMALS_CORRECT_RATING if correct else ANIMALS_WRONG_RATING
    logAnswer("animals", cardId, correct)
    return jsonify({
        "id": cardId,
        "correct": correct,
        "answer_display": f"{row['article']} {row['word']}",
        "note": row["english"] + (f" (also: {row['alternatives']})" if row["alternatives"] else ""),
        "confidence": changeConfidence("animals", cardId, rating),
    })


@app.route("/api/cases/next")
def nextCase() -> ResponseReturnValue:
    return nextCardResponse(getCaseCard(request.args.get("exclude", type=int)), "no nouns yet")


@app.route("/api/cases/check", methods=["POST"])
def checkCase() -> ResponseReturnValue:
    """Fälle: JSON {"id": 1, "case": "Dativ", "guess": "dem"}"""
    data = request.get_json(silent=True) or {}
    cardId, case, guess = data.get("id"), data.get("case"), (data.get("guess") or "").strip().lower()
    if not isinstance(cardId, int):
        return jsonify({"error": "id (integer) is required"}), 400
    if case not in german.CASE_ARTICLES or guess not in german.CASE_CHOICES:
        return jsonify({"error": "unknown case or article"}), 400
    row = queryOne("SELECT word, article FROM der WHERE id = %s", (cardId,))
    if row is None:
        return jsonify({"error": f"no noun with id {cardId}"}), 404

    answer = german.CASE_ARTICLES[case][row["article"]]
    correct = guess == answer
    rating = CASE_CORRECT_RATING if correct else CASE_WRONG_RATING
    logAnswer("cases", cardId, correct)
    sentence = german.CASE_SENTENCES[case][0].format(noun=row["word"]).replace("___", answer)
    return jsonify({
        "id": cardId,
        "correct": correct,
        "answer": answer,
        "sentence": sentence,
        "note": f"{case}, {row['article']}-word: {row['article']} {row['word']}",
        "confidence": changeConfidence("cases", cardId, rating),
    })


# Welcher Fall? quiz: which case is the [bracketed] phrase in?
WHICH_CASE_CORRECT_RATING = 4
WHICH_CASE_WRONG_RATING = 2


def seedCaseSentences() -> None:
    """Add the starter sentences from german.py (the A1 ones and the first Genitiv ones)
    if there are no A1 sentences yet. (Checking for an empty table didn't work on a new
    database: the migrations add A2-B2 sentences first, so the starters never came.)
    INSERT IGNORE + the UNIQUE sentence column mean two workers starting at once
    can't add them twice."""
    if queryCount("SELECT COUNT(*) AS n FROM case_sentences WHERE level = 'A1'") == 0:
        for sentence, english, case, reason in german.CASE_SENTENCE_SEED:
            level = "A2" if case == "Genitiv" else "A1"
            execute(
                "INSERT IGNORE INTO case_sentences (sentence, english, grammatical_case, reason, level) "
                "VALUES (%s, %s, %s, %s, %s)",
                (sentence, english, case, reason, level),
            )


seedCaseSentences()


def getWhichCaseCard(excludeId: int | None = None, onlyId: int | None = None) -> Row | None:
    """Welcher Fall? card: the sentence split around the phrase to identify.
    The case and reason are left out until the user answers."""
    rows = cardRows("which_case", "t.id, t.sentence, t.english, t.level", onlyId=onlyId)
    card = choose(rows, excludeId, onlyId)
    if card is not None:
        card["before"], card["phrase"], card["after"] = german.splitPhrase(card.pop("sentence"))
        card["plain"] = card["before"] + card["phrase"] + card["after"]
    return card


@app.route("/quizes/which-case")
def quizWhichCase() -> ResponseReturnValue:
    return renderQuiz("quizes/which_case.html", getWhichCaseCard(onlyId=requestedCard()), cases=german.CASE_NAMES)


@app.route("/api/which-case/next")
def nextWhichCase() -> ResponseReturnValue:
    return nextCardResponse(getWhichCaseCard(request.args.get("exclude", type=int)), "no case sentences yet")


@app.route("/api/which-case/check", methods=["POST"])
def checkWhichCase() -> ResponseReturnValue:
    """Welcher Fall?: JSON {"id": 1, "guess": "Dativ"}"""
    data = request.get_json(silent=True) or {}
    cardId, guess = data.get("id"), data.get("guess")
    if not isinstance(cardId, int):
        return jsonify({"error": "id (integer) is required"}), 400
    if guess not in german.CASE_NAMES:
        return jsonify({"error": f"guess must be one of {german.CASE_NAMES}"}), 400
    row = queryOne("SELECT grammatical_case, reason FROM case_sentences WHERE id = %s", (cardId,))
    if row is None:
        return jsonify({"error": f"no case sentence with id {cardId}"}), 404

    correct = guess == row["grammatical_case"]
    rating = WHICH_CASE_CORRECT_RATING if correct else WHICH_CASE_WRONG_RATING
    logAnswer("which_case", cardId, correct)
    return jsonify({
        "id": cardId,
        "correct": correct,
        "answer": row["grammatical_case"],
        "reason": row["reason"],
        "confidence": changeConfidence("which_case", cardId, rating),
    })


@app.route("/api/numbers/next")
def nextNumber() -> ResponseReturnValue:
    return jsonify(randomNumberCard())


@app.route("/api/numbers/check", methods=["POST"])
def checkNumber() -> ResponseReturnValue:
    """Zahlen: JSON {"kind": "number", "value": 47, "answer": "..."}
    or {"kind": "time", "hour": 14, "minute": 30, "answer": "..."}. No confidence is stored."""
    data = request.get_json(silent=True) or {}
    answer = (data.get("answer") or "").strip()
    try:
        if data.get("kind") == "number":
            value = int(data["value"])
            standard = german.numberToGerman(value)  # shown as the answer, the rest as "also right"
            accepted = [standard] + sorted(german.numberAnswers(value) - {standard}, key=len, reverse=True)
        elif data.get("kind") == "time":
            hour, minute = int(data["hour"]), int(data["minute"])
            if not (0 <= hour < 24 and minute % 5 == 0 and 0 <= minute < 60):
                raise ValueError
            accepted = list(dict.fromkeys(german.timeAnswers(hour, minute)))
        else:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "kind with a valid value (or hour/minute) is required"}), 400
    if not answer:
        return jsonify({"error": "answer is required"}), 400

    correct = german.normalizeSpoken(answer) in {german.normalizeSpoken(a) for a in accepted}
    logAnswer("numbers", None, correct)
    return jsonify({
        "correct": correct,
        "answer_display": accepted[0],
        "note": ("Also right: " + ", ".join(accepted[1:])) if len(accepted) > 1 else "",
    })


# =====================================================================
# Heute lernen (daily session), Fortschritt (progress), Einstellungen (settings)
# =====================================================================

def cardLabel(row: Row) -> str:
    """A card as short text, e.g. "die Katze" or "Ich habe Hunger."."""
    if "sentence" in row:
        return str(row["sentence"]).replace("[", "").replace("]", "")
    if "infinitive" in row:
        return str(row["infinitive"])
    if "article" in row:
        return f"{row['article']} {row['word']}"
    return str(row["german"])


def quizCards(key: str, levelsOnly: bool = True) -> list[Row]:
    """Every card a quiz could show, with your confidence and a text label."""
    q = QUIZZES[key]
    if "table" not in q:
        return []
    fields = ", ".join(f"t.{f.strip()}" for f in ["id", *q.get("fields", "").split(",")])
    rows = cardRows(key, fields, q.get("where", ""), allLevels=not levelsOnly)
    keep = q.get("keep")
    rows = [r for r in rows if keep is None or keep(r)]
    for r in rows:
        r["quiz"], r["label"] = key, cardLabel(r)
    return rows


def todayLocal() -> date:
    return datetime.now(TIMEZONE).date()


def localDate(value: datetime) -> date:
    """A UTC answered_at value (datetime or text) -> the date in your time zone."""
    moment = value if isinstance(value, datetime) else datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")
    return moment.replace(tzinfo=timezone.utc).astimezone(TIMEZONE).date()


def answersSince(days: int) -> list[Row]:
    """Your logged answers from the last `days` days, oldest first (none for guests)."""
    userId = currentUserId()
    if userId is None:
        return []
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    return query(
        "SELECT quiz, card_id, correct, answered_at FROM answers "
        "WHERE user_id = %s AND answered_at >= %s ORDER BY answered_at, id",
        (userId, since),
    )


def dailyStats() -> dict[str, Any]:
    """Today's answer count vs the goal, and the streak of days the goal was met.
    Today only breaks the streak once it's over, so an unfinished today doesn't reset it."""
    perDay: dict[date, int] = {}
    for r in answersSince(400):
        day = localDate(r["answered_at"])
        perDay[day] = perDay.get(day, 0) + 1
    today, goal = todayLocal(), dailyGoal()
    streak, day = 0, today
    if perDay.get(today, 0) < goal:
        day -= timedelta(days=1)
    while perDay.get(day, 0) >= goal:
        streak += 1
        day -= timedelta(days=1)
    return {"today": perDay.get(today, 0), "goal": goal, "streak": streak,
            "goal_met": perDay.get(today, 0) >= goal}


def recentMistakes() -> list[tuple[str, int]]:
    """Cards whose latest answer in the last MISTAKES_DAYS days was wrong, newest first."""
    latest: dict[tuple[str, int], tuple[bool, str]] = {}
    for r in answersSince(MISTAKES_DAYS):
        if r["card_id"] is not None and r["quiz"] in QUIZZES and "table" in QUIZZES[r["quiz"]]:
            latest[(r["quiz"], r["card_id"])] = (bool(r["correct"]), str(r["answered_at"]))
    wrong = [(key, when) for key, (correct, when) in latest.items() if not correct]
    return [key for key, _ in sorted(wrong, key=lambda kw: kw[1], reverse=True)]


def buildDailyItems(mode: str) -> list[list]:
    """The cards for one session, as [quiz, card id] pairs.
    "mix": DAILY_SESSION_SIZE cards from every quiz, weak cards more likely (weighted
    random without repeats). "mistakes": the cards you recently got wrong."""
    if mode == "mistakes":
        return [list(key) for key in recentMistakes()[:DAILY_SESSION_SIZE]]
    cards = [card for key in QUIZZES for card in quizCards(key)]
    # Weighted sampling without replacement: weight = 1 - confidence, like the quizzes
    ranked = sorted(cards, key=lambda c: random.random() ** (1 / max(1 - c["confidence"], 0.01)), reverse=True)
    items: list[list] = [[c["quiz"], c["id"]] for c in ranked[:DAILY_SESSION_SIZE - 1]]
    # Zahlen & Uhrzeit has no stored cards (every number is random), so it can't be picked
    # above: every session gets one Zahlen card, somewhere in the middle (card id None)
    items.insert(random.randint(0, len(items)), ["numbers", None])
    return items


@app.context_processor
def dailyBanner() -> dict[str, Any]:
    """On a quiz page opened from Heute lernen, the "card 5 / 20" bar at the top."""
    plan = session.get("daily") if request.args.get("daily") else None
    if not plan:
        return {"dailyBanner": None}
    return {"dailyBanner": {"position": plan.get("position", 0), "total": plan["total"]}}


@app.route("/daily")
def daily() -> ResponseReturnValue:
    return render_template(
        "daily.html", stats=dailyStats(), mistakes=len(recentMistakes()), sessionSize=DAILY_SESSION_SIZE,
        active=session.get("daily"), done=bool(request.args.get("done")), empty=request.args.get("empty"),
        mistakesDays=MISTAKES_DAYS,
    )


@app.route("/daily/start")
def dailyStart() -> ResponseReturnValue:
    mode = "mistakes" if request.args.get("mode") == "mistakes" else "mix"
    items = buildDailyItems(mode)
    if not items:
        return redirect(url_for("daily", empty=mode))
    session["daily"] = {"items": items, "total": len(items), "position": 0, "mode": mode}
    return redirect(url_for("dailyNext"))


@app.route("/daily/next")
def dailyNext() -> ResponseReturnValue:
    """Go to the next card of the session, or back to the daily page when it's finished."""
    plan = session.get("daily")
    if not plan or not plan["items"]:
        session.pop("daily", None)
        return redirect(url_for("daily", done=1))
    quiz, cardId = plan["items"].pop(0)
    plan.setdefault("seen", []).append([quiz, cardId])
    plan["position"] = plan["total"] - len(plan["items"])
    session["daily"] = plan
    return redirect(url_for(QUIZZES[quiz]["endpoint"], card=cardId, daily=1))


# Quizzes you can skip in a session (e.g. Hören when you can't play sound right now).
# A skipped card doesn't count; a card from another quiz is added to the end instead.
SKIPPABLE_QUIZZES = ("listen",)


@app.route("/daily/skip")
def dailySkip() -> ResponseReturnValue:
    """Skip the current card and add a replacement (not from a skippable quiz) to the end."""
    plan = session.get("daily")
    if not plan:
        return redirect(url_for("daily"))
    taken = {tuple(item) for item in plan["items"] + plan.get("seen", [])}
    cards = [card for key in QUIZZES if key not in SKIPPABLE_QUIZZES for card in quizCards(key)
             if (key, card["id"]) not in taken]
    if cards:
        # Same weighting as the quizzes: weaker cards are more likely
        pick = random.choices(cards, weights=[max(1 - c["confidence"], 0.01) for c in cards])[0]
        plan["items"].append([pick["quiz"], pick["id"]])
    else:
        plan["total"] -= 1  # nothing left to add (very unlikely), so the session is one card shorter
    session["daily"] = plan
    return redirect(url_for("dailyNext"))


@app.route("/daily/stop")
def dailyStop() -> ResponseReturnValue:
    session.pop("daily", None)
    return redirect(url_for("daily"))


@app.route("/progress")
def progress() -> ResponseReturnValue:
    """Fortschritt: answers per day, accuracy per quiz, weakest cards."""
    today = todayLocal()
    days = [today - timedelta(days=i) for i in range(13, -1, -1)]
    perDay: dict[date, dict[str, Any]] = {d: {"date": d, "total": 0, "right": 0} for d in days}
    perQuiz: dict[str, dict[str, int]] = {}
    for r in answersSince(30):
        day = localDate(r["answered_at"])
        if day in perDay:
            perDay[day]["total"] += 1
            perDay[day]["right"] += int(r["correct"])
        stats = perQuiz.setdefault(r["quiz"], {"total": 0, "right": 0})
        stats["total"] += 1
        stats["right"] += int(r["correct"])

    quizRows = [
        {"title": QUIZZES[key]["title"], "endpoint": QUIZZES[key]["endpoint"], **perQuiz[key]}
        for key in QUIZZES if key in perQuiz
    ]
    weakest = sorted(
        (c for key in QUIZZES for c in quizCards(key, levelsOnly=False) if c["confidence"] < 0.5),
        key=lambda c: c["confidence"],
    )[:15]
    for c in weakest:
        c["quiz_title"] = QUIZZES[c["quiz"]]["title"]
        c["endpoint"] = QUIZZES[c["quiz"]]["endpoint"]

    return render_template(
        "progress.html", stats=dailyStats(), days=list(perDay.values()),
        maxDay=max([d["total"] for d in perDay.values()] + [1]), quizRows=quizRows,
        weakest=weakest, mistakes=len(recentMistakes()), mistakesDays=MISTAKES_DAYS,
    )


@app.route("/settings")
def settings() -> ResponseReturnValue:
    return render_template(
        "settings.html", decayEnabled=getSetting("decay_enabled") == "1", levels=LEVELS,
        activeLevels=activeLevels(), dailyGoal=dailyGoal(),
        decayThreshold=DECAY_THRESHOLD, decayAmount=DECAY_AMOUNT,
    )


@app.route("/api/settings", methods=["POST"])
def apiSettings() -> ResponseReturnValue:
    """Change settings. JSON with any of:
    {"decay_enabled": true, "levels": ["A1", "A2"], "daily_goal": 20}"""
    if currentUserId() is None:
        return jsonify({"error": "log in to save settings"}), 403
    data = request.get_json(silent=True) or {}
    if "levels" in data:
        levels = [lvl for lvl in LEVELS if lvl in (data["levels"] or [])]
        if not levels:
            return jsonify({"error": "pick at least one level"}), 400
        setSetting("levels", ",".join(levels))
    if "daily_goal" in data:
        try:
            goal = int(data["daily_goal"])
        except (TypeError, ValueError):
            goal = 0
        if not 1 <= goal <= 500:
            return jsonify({"error": "daily goal must be between 1 and 500"}), 400
        setSetting("daily_goal", str(goal))
    if "decay_enabled" in data:
        setSetting("decay_enabled", "1" if data["decay_enabled"] else "0")
    return jsonify({"decay_enabled": getSetting("decay_enabled") == "1",
                    "levels": activeLevels(), "daily_goal": dailyGoal()})


# Only start Flask's dev server when running "python app.py" directly.
# Gunicorn imports this file and serves `app` itself, so it must not call app.run().
if __name__ == "__main__":
    app.run(debug=True)
