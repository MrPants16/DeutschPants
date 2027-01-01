"""The quizzes, Heute lernen, Grammatik and the DeepL protection."""
import re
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
    "/quizes/order", "/quizes/listen", "/quizes/plural", "/quizes/cases", "/quizes/numbers", "/quizes/which-case", "/quizes/colors", "/quizes/animals",
])
def testPagesLoad(loggedIn: FlaskClient, path: str) -> None:
    assert loggedIn.get(path).status_code == 200


@pytest.mark.parametrize("quiz", ["words", "der", "verbs", "nouns", "translate", "order", "listen",
                                  "plural", "cases", "which-case", "numbers", "colors", "animals"])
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


# ----- "Almost right": one more try (Übersetzen, Hören, Satzbau) -----

@pytest.fixture
def berlinSentence(appModule: ModuleType) -> dict:
    """A five-word sentence, so one word out of place is 4 of 5 = 80%."""
    import db

    german = "Wir fahren morgen nach Berlin."
    if db.queryOne("SELECT id FROM words WHERE german = %s", (german,)) is None:
        db.execute("INSERT INTO words (english, german) VALUES ('We are going to Berlin tomorrow.', %s)", (german,))
    row = db.queryOne("SELECT id, english, german FROM words WHERE german = %s", (german,))
    assert row is not None
    return row


def answerCount(username: str) -> int:
    import db

    return db.queryCount("SELECT COUNT(*) AS n FROM answers WHERE user_id = %s", (userRow(username)["id"],))


def testSimilarityMeasures(appModule: ModuleType) -> None:
    assert appModule.typedSimilarity("Ich hab Hunger", "Ich habe Hunger.") > 0.9
    assert appModule.typedSimilarity("Ich bin müde", "Ich habe Hunger.") < 0.8
    assert appModule.orderSimilarity("Wir fahren nach Berlin morgen", "Wir fahren morgen nach Berlin.") == (0.8, 4, 5)
    assert appModule.orderSimilarity("Hunger habe ich", "Ich habe Hunger.")[0] < 0.8


def testNearMissGetsOneRetryThenIsMarked(loggedIn: FlaskClient, username: str, hungrySentence: dict) -> None:
    body = {"id": hungrySentence["id"], "answer": "Ich hab Hunger"}
    before = answerCount(username)
    first = jsonOf(postJson(loggedIn, "/api/translate/check", body))
    assert first["almost"] and "%" in first["hint"]
    assert "german" not in first and "answer_display" not in first  # the answer isn't given away
    assert answerCount(username) == before  # nothing saved yet
    second = jsonOf(postJson(loggedIn, "/api/translate/check", body))
    assert "almost" not in second and second["correct"] is False
    assert second["answer_display"] == "Ich habe Hunger."
    assert answerCount(username) == before + 1


def testRetryCanBeRight(loggedIn: FlaskClient, hungrySentence: dict) -> None:
    postJson(loggedIn, "/api/translate/check", {"id": hungrySentence["id"], "answer": "Ich hab Hunger"})
    result = jsonOf(postJson(loggedIn, "/api/translate/check", {"id": hungrySentence["id"], "answer": "Ich habe Hunger"}))
    assert result["correct"] is True


def testFarOffAnswerIsMarkedStraightAway(loggedIn: FlaskClient, hungrySentence: dict) -> None:
    result = jsonOf(postJson(loggedIn, "/api/translate/check", {"id": hungrySentence["id"], "answer": "Etwas ganz anderes"}))
    assert "almost" not in result and result["correct"] is False


def testListenRetry(client: FlaskClient, hungrySentence: dict) -> None:
    body = {"id": hungrySentence["id"], "answer": "Ich habe Hungr"}
    assert jsonOf(postJson(client, "/api/listen/check", body))["almost"]
    assert jsonOf(postJson(client, "/api/listen/check", body))["correct"] is False


def testOrderRetry(client: FlaskClient, berlinSentence: dict) -> None:
    body = {"id": berlinSentence["id"], "answer": "Wir fahren nach Berlin morgen"}
    first = jsonOf(postJson(client, "/api/order/check", body))
    assert first["almost"] and "4 of 5" in first["hint"]
    assert jsonOf(postJson(client, "/api/order/check", body))["correct"] is False


def testOrderFarOffIsMarked(client: FlaskClient, berlinSentence: dict) -> None:
    body = {"id": berlinSentence["id"], "answer": "Berlin nach morgen fahren Wir"}
    assert "almost" not in jsonOf(postJson(client, "/api/order/check", body))


# ----- Farben -----

def colorId(name: str) -> int:
    import db

    row = db.queryOne("SELECT id FROM colors WHERE german = %s", (name,))
    assert row is not None, f"no colour {name!r}"
    return int(row["id"])


def testColorCardHidesTheAnswer(client: FlaskClient) -> None:
    card = jsonOf(client.get("/api/colors/next"))
    assert re.fullmatch(r"#[0-9A-Fa-f]{6}", card["hex"]) and card["prompt"] == "Welche Farbe ist das?"
    assert "german" not in card and "english" not in card and "alternatives" not in card


@pytest.mark.parametrize("name, answer, correct", [
    ("Blau", "Blau", True),
    ("Blau", "blau", True),
    ("Blau", "das Blau", True),
    ("Weiß", "weiss", True),
    ("Rosa", "Pink", True),
    ("Lila", "violett", True),
    ("Dunkelrot", "Weinrot", True),
    ("Grün", "grun", False),  # umlauts matter, like the other quizzes
    ("Blau", "Rot", False),
    ("Blau", "blue", False),
])
def testColorAnswers(client: FlaskClient, name: str, answer: str, correct: bool) -> None:
    result = jsonOf(postJson(client, "/api/colors/check", {"id": colorId(name), "answer": answer}))
    assert result["correct"] is correct and result["answer_display"] == name


def testColorNoteGivesEnglishAndAlternatives(client: FlaskClient) -> None:
    result = jsonOf(postJson(client, "/api/colors/check", {"id": colorId("Türkis"), "answer": "Blau"}))
    assert result["note"] == "Teal (also: Petrol, Blaugrün)"


def testColorsInAlleWoerter(client: FlaskClient) -> None:
    page = client.get("/words").get_data(as_text=True)
    assert "Farben (Colours)" in page and "Schwarz" in page


def testColorsOnHomePage(client: FlaskClient) -> None:
    assert 'href="/quizes/colors"' in client.get("/").get_data(as_text=True)


def testColorsInHeuteLernen(loggedIn: FlaskClient, appModule: ModuleType) -> None:
    with appModule.app.test_request_context():
        pool = appModule.quizCards("colors")
    assert pool and appModule.cardLabel(pool[0]) == pool[0]["german"]
    # A Farben card opened from a session shows the daily banner
    with loggedIn.session_transaction() as session:
        session["daily"] = {"items": [["colors", pool[0]["id"]]], "total": 1, "position": 0, "mode": "mix"}
    response = loggedIn.get("/daily/next")
    assert "/quizes/colors?card=" in response.headers["Location"]
    page = loggedIn.get(response.headers["Location"]).get_data(as_text=True)
    assert "daily-banner" in page and 'id="color-swatch"' in page



# ----- Tiere -----

def animalId(word: str) -> int:
    import db

    row = db.queryOne("SELECT id FROM animals WHERE word = %s", (word,))
    assert row is not None, f"no animal {word!r}"
    return int(row["id"])


def testAnimalLevels(appModule: ModuleType) -> None:
    import db

    counts = {r["level"]: r["n"] for r in db.query("SELECT level, COUNT(*) AS n FROM animals GROUP BY level")}
    assert counts == {"A1": 10, "A2": 5, "B1": 10}


def testAnimalPicturesExist(appModule: ModuleType) -> None:
    import db
    from pathlib import Path

    folder = Path(appModule.app.static_folder or "static") / "img" / "animals"
    for row in db.query("SELECT word, image FROM animals"):
        assert (folder / row["image"]).is_file(), row
        assert row["word"].lower() not in row["image"].lower()  # the file name doesn't give it away


def testAnimalCardHidesTheAnswer(client: FlaskClient) -> None:
    card = jsonOf(client.get("/api/animals/next"))
    assert card["prompt"] == "Was ist das?" and re.fullmatch(r"tier-\d+\.svg", card["image"])
    assert "word" not in card and "article" not in card and "english" not in card
    assert client.get(f"/static/img/animals/{card['image']}").status_code == 200


@pytest.mark.parametrize("word, answer, correct", [
    ("Hund", "Hund", True),
    ("Hund", "der Hund", True),
    ("Hund", "Der Hund.", True),
    ("Hund", "die Hund", False),  # a wrong article is wrong
    ("Hase", "das Kaninchen", True),
    ("Hase", "Kaninchen", True),
    ("Hase", "der Kaninchen", False),
    ("Bär", "Bar", False),  # umlauts matter
    ("Eichhörnchen", "das eichhörnchen", True),
    ("Katze", "Hund", False),
])
def testAnimalAnswers(client: FlaskClient, word: str, answer: str, correct: bool) -> None:
    result = jsonOf(postJson(client, "/api/animals/check", {"id": animalId(word), "answer": answer}))
    assert result["correct"] is correct


def testAnimalFeedback(client: FlaskClient) -> None:
    result = jsonOf(postJson(client, "/api/animals/check", {"id": animalId("Hase"), "answer": "x"}))
    assert result["answer_display"] == "der Hase" and result["note"] == "Rabbit (also: das Kaninchen)"


def testAnimalsInAlleWoerterAndHome(client: FlaskClient, appModule: ModuleType) -> None:
    assert "Tiere (Animals)" in client.get("/words").get_data(as_text=True)
    assert 'href="/quizes/animals"' in client.get("/").get_data(as_text=True)
    with appModule.app.test_request_context():
        assert appModule.cardLabel(appModule.quizCards("animals")[0]).split()[0] in ("der", "die", "das")


def testColorsAreTheStandardOnes(appModule: ModuleType) -> None:
    import content_seed
    import db

    stored = {r["german"]: r["hex"] for r in db.query("SELECT german, hex FROM colors")}
    assert stored == {german: hexColor for german, _, _, hexColor, _ in content_seed.COLORS + content_seed.COLORS_SHADES}
    assert stored["Rot"] == "#FF0000" and stored["Gold"] == "#D4AF37"


def testColorShadesAtB1AndB2(appModule: ModuleType) -> None:
    import db

    counts = {r["level"]: r["n"] for r in db.query("SELECT level, COUNT(*) AS n FROM colors GROUP BY level")}
    assert counts == {"A1": 11, "A2": 7, "B1": 12, "B2": 8}
    assert appModule.shadeBase("Hellgrün") == "Grün" and appModule.shadeBase("Blau") is None


@pytest.mark.parametrize("name, answer, correct", [
    ("Hellgrün", "hellgrün", True),
    ("Dunkelblau", "Dunkelblau", True),
    ("Helllila", "hell-lila", True),
    ("Helllila", "Hellviolett", True),
    ("Hellblau", "Dunkelblau", False),
])
def testColorShadeAnswers(client: FlaskClient, name: str, answer: str, correct: bool) -> None:
    assert jsonOf(postJson(client, "/api/colors/check", {"id": colorId(name), "answer": answer}))["correct"] is correct


def testBaseColourForAShadeGetsOneMoreTry(client: FlaskClient) -> None:
    body = {"id": colorId("Hellblau"), "answer": "Blau"}
    first = jsonOf(postJson(client, "/api/colors/check", body))
    assert first["almost"] and "shade of Blau" in first["hint"] and "answer_display" not in first
    second = jsonOf(postJson(client, "/api/colors/check", body))
    assert second["correct"] is False and second["answer_display"] == "Hellblau"


# ----- Every quiz is in Heute lernen -----

def testEveryQuizCanComeUpInHeuteLernen(appModule: ModuleType) -> None:
    """Quizzes with stored cards are picked from their cards; Zahlen is added to every session."""
    with appModule.app.test_request_context():
        for key, info in appModule.QUIZZES.items():
            if "table" in info:
                assert appModule.quizCards(key, levelsOnly=False), f"{key} has no cards for Heute lernen"
            else:
                assert key == "numbers"


def testEverySessionHasOneZahlenCard(loggedIn: FlaskClient) -> None:
    for _ in range(5):
        loggedIn.get("/daily/start?mode=mix")
        with loggedIn.session_transaction() as session:
            plan = session["daily"]
        quizzes = [quiz for quiz, _ in plan["items"]]
        assert quizzes.count("numbers") == 1 and plan["total"] == len(quizzes) == 10


def testZahlenInASession(loggedIn: FlaskClient) -> None:
    with loggedIn.session_transaction() as session:
        session["daily"] = {"items": [["numbers", None]], "total": 1, "position": 0, "mode": "mix"}
    response = loggedIn.get("/daily/next")
    assert response.headers["Location"] == "/quizes/numbers?daily=1"
    page = loggedIn.get(response.headers["Location"]).get_data(as_text=True)
    assert "daily-banner" in page and 'data-daily="1"' in page
    assert "done=1" in loggedIn.get("/daily/next").headers["Location"]
