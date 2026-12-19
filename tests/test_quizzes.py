"""The quizzes, Heute lernen, Grammatik and the DeepL protection."""
from types import ModuleType

import pytest
from flask.testing import FlaskClient

from conftest import FakeDeepl, jsonOf, postJson, userRow


@pytest.fixture
def hungrySentence(appModule: ModuleType) -> dict:
    """A sentence card the fake DeepL knows: "I am hungry." = "Ich habe Hunger."."""
    import db

    row = db.queryOne("SELECT id, english, german FROM words WHERE english = 'I am hungry.'")
    if row is None:
        db.execute("INSERT INTO words (english, german) VALUES ('I am hungry.', 'Ich habe Hunger.')")
        row = db.queryOne("SELECT id, english, german FROM words WHERE english = 'I am hungry.'")
    assert row is not None
    return row


# ----- Every quiz page loads, and its first card works -----

@pytest.mark.parametrize("path", [
    "/", "/daily", "/progress", "/grammar", "/translator", "/words", "/settings",
    "/quizes/sentences", "/quizes/der", "/quizes/verbs", "/quizes/nouns", "/quizes/translate",
    "/quizes/order", "/quizes/listen", "/quizes/plural", "/quizes/cases", "/quizes/numbers", "/quizes/which-case",
])
def testPagesLoad(loggedIn: FlaskClient, path: str) -> None:
    assert loggedIn.get(path).status_code == 200


@pytest.mark.parametrize("quiz", ["words", "der", "verbs", "nouns", "translate", "order", "listen",
                                  "plural", "cases", "which-case", "numbers"])
def testNextCard(client: FlaskClient, quiz: str) -> None:
    response = client.get(f"/api/{quiz}/next")
    assert response.status_code == 200 and response.is_json


def testDerGuessChangesConfidence(loggedIn: FlaskClient) -> None:
    card = jsonOf(loggedIn.get("/api/der/next"))
    result = jsonOf(postJson(loggedIn, "/api/der/guess", {"id": card["id"], "guess": "der"}))
    assert result["confidence"] != card["confidence"]
    assert result["correct"] == (result["article"] == "der")


def testGuestAnswersAreNotSaved(client: FlaskClient) -> None:
    card = jsonOf(client.get("/api/der/next"))
    result = jsonOf(postJson(client, "/api/der/guess", {"id": card["id"], "guess": "die"}))
    assert result["confidence"] == 0.5


@pytest.mark.parametrize("body, correct", [
    ({"kind": "number", "value": 101, "answer": "hundertundeins"}, True),
    ({"kind": "number", "value": 47, "answer": "sieben und vierzig"}, True),
    ({"kind": "number", "value": 47, "answer": "vierundsiebzig"}, False),
    ({"kind": "time", "hour": 0, "minute": 0, "answer": "Mitternacht"}, True),
    ({"kind": "time", "hour": 14, "minute": 30, "answer": "halb drei"}, True),
])
def testNumbers(client: FlaskClient, body: dict, correct: bool) -> None:
    assert postJson(client, "/api/numbers/check", body).json["correct"] == correct


def testNumbersShowTheStandardSpelling(client: FlaskClient) -> None:
    result = postJson(client, "/api/numbers/check", {"kind": "number", "value": 101, "answer": "x"}).json
    assert result["answer_display"] == "einhunderteins"


def testNumbersRejectNonsense(client: FlaskClient) -> None:
    response = postJson(client, "/api/numbers/check", {"kind": "number", "value": 10**9, "answer": "x"})
    assert response.status_code == 400


# ----- Übersetzen and the DeepL protection -----

def testExactAnswerNeedsNoDeepl(client: FlaskClient, fakeDeepl: FakeDeepl, hungrySentence: dict) -> None:
    result = postJson(client, "/api/translate/check", {"id": hungrySentence["id"], "answer": "ich habe hunger"}).json
    assert result["correct"] and fakeDeepl.calls == []


def testOtherRightAnswerIsCheckedOnceThenCached(client: FlaskClient, fakeDeepl: FakeDeepl, hungrySentence: dict) -> None:
    body = {"id": hungrySentence["id"], "answer": "Ich bin hungrig."}
    assert postJson(client, "/api/translate/check", body).json["correct"]
    assert len(fakeDeepl.calls) == 1
    fakeDeepl.calls.clear()
    assert postJson(client, "/api/translate/check", body).json["correct"]
    assert fakeDeepl.calls == []  # from translation_cache


def testDeeplFailureGivesPlainMessage(client: FlaskClient, fakeDeepl: FakeDeepl, hungrySentence: dict) -> None:
    fakeDeepl.fail = True
    response = postJson(client, "/api/translate/check", {"id": hungrySentence["id"], "answer": "Etwas ganz anderes"})
    assert response.status_code == 502
    assert "1234" not in response.get_data(as_text=True)  # DeepL's own error text isn't shown


def testTooLongAnswerIsRefused(client: FlaskClient, hungrySentence: dict) -> None:
    response = postJson(client, "/api/translate/check", {"id": hungrySentence["id"], "answer": "x" * 301})
    assert response.status_code == 400


def testTranslatorNeedsLogin(client: FlaskClient, fakeDeepl: FakeDeepl) -> None:
    response = postJson(client, "/api/translator", {"text": "Hallo Welt", "direction": "de-en"})
    assert response.status_code == 401 and fakeDeepl.calls == []


def testTranslatorWorksLoggedIn(loggedIn: FlaskClient, fakeDeepl: FakeDeepl) -> None:
    response = postJson(loggedIn, "/api/translator", {"text": "Hallo Welt", "direction": "de-en"})
    assert response.json["translation"] == "Hello world"


def testDailyDeeplLimit(loggedIn: FlaskClient, username: str, fakeDeepl: FakeDeepl, appModule: ModuleType) -> None:
    import db

    userId = userRow(username)["id"]
    db.execute("INSERT INTO deepl_usage (user_id, ip_hash, chars, used_at) VALUES (%s, %s, %s, UTC_TIMESTAMP())",
               (userId, "0" * 64, appModule.DEEPL_CHARS_PER_DAY))
    response = postJson(loggedIn, "/api/translator", {"text": "Hallo Welt", "direction": "de-en"})
    assert response.status_code == 429 and fakeDeepl.calls == []


# ----- Heute lernen -----

def testDailySessionHasTenCards(loggedIn: FlaskClient, appModule: ModuleType) -> None:
    loggedIn.get("/daily/start?mode=mix")
    with loggedIn.session_transaction() as session:
        plan = session["daily"]
    assert plan["total"] == appModule.DAILY_SESSION_SIZE == 10


def testDailySessionRunsToTheEnd(loggedIn: FlaskClient) -> None:
    response = loggedIn.get("/daily/start?mode=mix")
    for _ in range(12):
        response = loggedIn.get("/daily/next")
        if "done=1" in response.headers["Location"]:
            break
    assert "done=1" in response.headers["Location"]


# ----- Grammatik follows your levels -----

def testGrammarStartsWithProfileLevels(loggedIn: FlaskClient) -> None:
    postJson(loggedIn, "/api/settings", {"levels": ["A1"]})
    assert 'data-profile-levels="A1"' in loggedIn.get("/grammar").get_data(as_text=True)


def testGrammarGuestsUseTheirBrowser(client: FlaskClient) -> None:
    assert "data-profile-levels" not in client.get("/grammar").get_data(as_text=True)


def testB1GrammarRules(client: FlaskClient) -> None:
    page = client.get("/grammar").get_data(as_text=True)
    for slug in ("verbs_prepositions", "futur1", "plusquamperfekt", "infinitive_zu",
                 "indirect_questions", "temporal_clauses", "n_declension", "konjunktiv2", "relative_clauses"):
        assert f'id="{slug}" data-level="B1"' in page
