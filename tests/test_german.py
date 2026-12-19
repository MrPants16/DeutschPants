"""german.py: numbers, clock times and the case helpers. No database needed."""
import pytest

import german


@pytest.mark.parametrize("number, word", [
    (0, "null"), (1, "eins"), (16, "sechzehn"), (17, "siebzehn"), (21, "einundzwanzig"),
    (30, "dreißig"), (47, "siebenundvierzig"), (100, "einhundert"), (101, "einhunderteins"),
    (365, "dreihundertfünfundsechzig"), (1001, "eintausendeins"), (2026, "zweitausendsechsundzwanzig"),
    (999999, "neunhundertneunundneunzigtausendneunhundertneunundneunzig"),
])
def testNumberToGerman(number: int, word: str) -> None:
    assert german.numberToGerman(number) == word


@pytest.mark.parametrize("number", [-1, 1_000_000])
def testNumberOutOfRange(number: int) -> None:
    with pytest.raises(ValueError):
        german.numberToGerman(number)


@pytest.mark.parametrize("number, spelling", [
    (100, "hundert"), (101, "hundertundeins"), (101, "einhundertundeins"), (1001, "tausendundeins"),
    (2020, "zweitausendundzwanzig"), (1000, "tausend"),
])
def testOtherAcceptedSpellings(number: int, spelling: str) -> None:
    assert spelling in german.numberAnswers(number)


def testNoUndWithoutARest() -> None:
    assert german.numberAnswers(100) == {"einhundert", "hundert"}
    assert german.numberAnswers(47) == {"siebenundvierzig"}


@pytest.mark.parametrize("hour, minute, said", [
    (14, 30, "halb drei"), (14, 15, "viertel nach zwei"), (14, 45, "viertel vor drei"),
    (14, 25, "fünf vor halb drei"), (14, 0, "vierzehn uhr"), (1, 0, "ein uhr"), (0, 30, "halb eins"),
    (14, 30, "vierzehn uhr dreißig"), (0, 0, "mitternacht"), (12, 0, "mittag"), (12, 0, "zwölf uhr mittags"),
])
def testTimeAnswers(hour: int, minute: int, said: str) -> None:
    assert said in german.timeAnswers(hour, minute)


def testMittagOnlyAtNoon() -> None:
    assert "mittag" not in german.timeAnswers(13, 0)
    assert "mitternacht" not in german.timeAnswers(12, 0)


def testNormalizeSpoken() -> None:
    assert german.normalizeSpoken("Drei-ßig ") == german.normalizeSpoken("dreissig")


def testSplitPhrase() -> None:
    assert german.splitPhrase("Ich gebe [dem Mann] das Buch.") == ("Ich gebe ", "dem Mann", " das Buch.")
