"""German language rules used by the quizzes: numbers, clock times and case articles."""
import random

# ===== Numbers =====

ONES = [
    "null", "eins", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun",
    "zehn", "elf", "zwölf", "dreizehn", "vierzehn", "fünfzehn", "sechzehn", "siebzehn",
    "achtzehn", "neunzehn",
]
TENS = {
    20: "zwanzig", 30: "dreißig", 40: "vierzig", 50: "fünfzig",
    60: "sechzig", 70: "siebzig", 80: "achtzig", 90: "neunzig",
}


def _under100(n: int) -> str:
    if n < 20:
        return ONES[n]
    tens, unit = n // 10 * 10, n % 10
    if unit == 0:
        return TENS[tens]
    # 21 = einundzwanzig ("ein", not "eins", before "und")
    return ("ein" if unit == 1 else ONES[unit]) + "und" + TENS[tens]


def _under1000(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    text = (("ein" if hundreds == 1 else ONES[hundreds]) + "hundert") if hundreds else ""
    if rest or not text:
        text += _under100(rest)
    return text


def numberToGerman(n: int) -> str:
    """0..999999 as one German word, e.g. 47 -> "siebenundvierzig", 1001 -> "eintausendeins"."""
    if not 0 <= n < 1_000_000:
        raise ValueError("number out of range")
    thousands, rest = divmod(n, 1000)
    if not thousands:
        return _under1000(n)
    text = ("ein" if thousands == 1 else _under1000(thousands)) + "tausend"
    return text + (_under1000(rest) if rest else "")


def numberAnswers(n: int) -> set[str]:
    """Every accepted spelling. The first word shown as the answer is numberToGerman(n).
      - "einhundert" or "hundert", "eintausend" or "tausend"
      - an "und" before the last part under 100, as people often say it:
        101 "hundertundeins", 1001 "tausendundeins", 2020 "zweitausendundzwanzig"."""
    word: str = numberToGerman(n)
    answers: set[str] = {word}
    if n >= 100 and n % 100:
        tail: str = _under100(n % 100)
        head: str = word[:-len(tail)]
        if head.endswith(("hundert", "tausend")):
            answers.add(head + "und" + tail)
    for spelling in list(answers):
        for big in ("hundert", "tausend"):
            if spelling.startswith("ein" + big):
                answers.add(spelling[3:])
    return answers


# ===== Clock times =====

def _hourWord(h: int) -> str:
    """Hour as said in informal time: 1 -> "eins" (halb eins, Viertel nach eins)."""
    return numberToGerman(h)


def _uhrWord(h: int) -> str:
    """Hour before "Uhr": 1 -> "ein" (ein Uhr), otherwise the normal number."""
    return "ein" if h == 1 else numberToGerman(h)


def timeAnswers(hour: int, minute: int) -> list[str]:
    """Accepted German ways of saying hour:minute (24h clock, minute a multiple of 5).
    The first entry is the informal one shown as the answer."""
    h12 = hour % 12 or 12
    nxt = (hour + 1) % 12 or 12
    now, then = _hourWord(h12), _hourWord(nxt)

    informal = {
        0: [f"{_uhrWord(h12)} uhr", now],
        5: [f"fünf nach {now}"],
        10: [f"zehn nach {now}"],
        15: [f"viertel nach {now}"],
        20: [f"zwanzig nach {now}", f"zehn vor halb {then}"],
        25: [f"fünf vor halb {then}"],
        30: [f"halb {then}"],
        35: [f"fünf nach halb {then}"],
        40: [f"zwanzig vor {then}", f"zehn nach halb {then}"],
        45: [f"viertel vor {then}"],
        50: [f"zehn vor {then}"],
        55: [f"fünf vor {then}"],
    }[minute]

    # Formal: "vierzehn Uhr dreißig" (24h) and "zwei Uhr dreißig" (12h)
    formal = []
    for h in dict.fromkeys([hour, h12]):
        formal.append(f"{_uhrWord(h)} uhr" + (f" {numberToGerman(minute)}" if minute else ""))

    # Midnight and noon have their own words
    special: list[str] = []
    if (hour, minute) == (0, 0):
        special = ["mitternacht"]
    elif (hour, minute) == (12, 0):
        special = ["mittag", "zwölf uhr mittags"]

    return informal + formal + special


def randomTime() -> tuple[int, int]:
    return random.randrange(24), random.randrange(0, 60, 5)


def normalizeSpoken(text: str) -> str:
    """Loose compare for numbers/times: lowercase, ß = ss, no spaces/hyphens/punctuation."""
    text = text.lower().replace("ß", "ss")
    return "".join(ch for ch in text if ch.isalnum())


# ===== Cases (Fälle) =====

# Definite article for each case and gender
CASE_ARTICLES = {
    "Nominativ": {"der": "der", "die": "die", "das": "das"},
    "Akkusativ": {"der": "den", "die": "die", "das": "das"},
    "Dativ": {"der": "dem", "die": "der", "das": "dem"},
}

# One sentence per case; ___ is where the article goes
CASE_SENTENCES = {
    "Nominativ": ("Wo ist ___ {noun}?", "Where is the {english}?"),
    "Akkusativ": ("Ich suche ___ {noun}.", "I'm looking for the {english}."),
    "Dativ": ("Was ist mit ___ {noun}?", "What about the {english}?"),
}

# Weak nouns change their own ending in these cases (den Namen, dem Namen),
# so they're left out of the Fälle quiz to keep it about the article only.
WEAK_NOUNS = {"Name", "Herr", "Junge", "Student", "Kollege", "Mensch", "Nachbar", "Junge"}

CASE_CHOICES = ["der", "die", "das", "den", "dem"]


# ===== "Welcher Fall?" quiz: which case is the [bracketed] phrase in? =====

CASE_NAMES = ["Nominativ", "Akkusativ", "Dativ", "Genitiv"]

# Starter sentences, added to the case_sentences table when it's empty.
# (sentence with [phrase], english, case, reason shown after answering)
CASE_SENTENCE_SEED = [
    # ----- Nominativ: the subject, or after sein / werden -----
    ("[Der Hund] schläft im Garten.", "The dog is sleeping in the garden.", "Nominativ", "It's the subject: who is sleeping? The dog."),
    ("[Meine Schwester] wohnt in Berlin.", "My sister lives in Berlin.", "Nominativ", "It's the subject: who lives in Berlin?"),
    ("Das ist [mein Bruder].", "That is my brother.", "Nominativ", "After sein (to be), the noun is also Nominativ."),
    ("Morgen kommt [der Lehrer] nicht.", "The teacher isn't coming tomorrow.", "Nominativ", "Still the subject, even though it comes after the verb."),
    ("[Die Kinder] spielen Fußball.", "The children are playing football.", "Nominativ", "It's the subject: who is playing?"),
    ("Wo ist [der Bahnhof]?", "Where is the train station?", "Nominativ", "It's the subject of ist: what is where?"),
    ("[Das Wetter] ist heute schön.", "The weather is nice today.", "Nominativ", "It's the subject: what is nice?"),
    ("Er wird [ein guter Arzt].", "He's going to be a good doctor.", "Nominativ", "After werden (to become), the noun is also Nominativ."),
    ("Heute scheint [die Sonne].", "The sun is shining today.", "Nominativ", "It's the subject: what is shining? (die stays die)"),
    ("[Mein Vater] kocht gern.", "My father likes to cook.", "Nominativ", "It's the subject: who likes cooking?"),
    # ----- Akkusativ: the direct object, after für/durch/ohne/gegen/um, es gibt, or movement -----
    ("Ich sehe [den Hund].", "I see the dog.", "Akkusativ", "Direct object: what do I see? der → den."),
    ("Wir kaufen [einen neuen Tisch].", "We're buying a new table.", "Akkusativ", "Direct object: what are we buying? ein → einen."),
    ("Das Geschenk ist für [meine Mutter].", "The present is for my mother.", "Akkusativ", "für always takes the Akkusativ."),
    ("Ich habe [keinen Hunger].", "I'm not hungry.", "Akkusativ", "haben takes a direct object: kein → keinen."),
    ("Wir gehen durch [den Park].", "We're walking through the park.", "Akkusativ", "durch always takes the Akkusativ."),
    ("Sie trinkt [einen Kaffee].", "She's drinking a coffee.", "Akkusativ", "Direct object: what is she drinking?"),
    ("Ich warte auf [den Bus].", "I'm waiting for the bus.", "Akkusativ", "warten auf + Akkusativ (a fixed verb + preposition pair)."),
    ("Er geht ohne [seinen Schlüssel].", "He's leaving without his key.", "Akkusativ", "ohne always takes the Akkusativ."),
    ("Wir fahren in [die Stadt].", "We're driving into town.", "Akkusativ", "in + movement to a place (wohin? where to?) takes the Akkusativ."),
    ("Es gibt [einen Supermarkt] um die Ecke.", "There's a supermarket around the corner.", "Akkusativ", "es gibt (there is) always takes the Akkusativ."),
    # ----- Dativ: the indirect object, after mit/bei/von/zu/aus/nach/seit, Dativ verbs, or location -----
    ("Ich gebe [dem Mann] das Buch.", "I give the man the book.", "Dativ", "Indirect object: to whom do I give it? der → dem."),
    ("Wir fahren mit [dem Zug].", "We're going by train.", "Dativ", "mit always takes the Dativ."),
    ("Er wohnt bei [seinen Eltern].", "He lives with his parents.", "Dativ", "bei always takes the Dativ (plural adds -n: seinen Eltern)."),
    ("Ich helfe [meiner Freundin].", "I'm helping my friend.", "Dativ", "helfen is a Dativ verb: you help TO someone. meine → meiner."),
    ("Das Buch gehört [dem Lehrer].", "The book belongs to the teacher.", "Dativ", "gehören is a Dativ verb: it belongs TO someone."),
    ("Nach [dem Essen] gehen wir spazieren.", "After the meal we're going for a walk.", "Dativ", "nach always takes the Dativ."),
    ("Die Katze schläft auf [dem Sofa].", "The cat is sleeping on the sofa.", "Dativ", "auf + a location (wo? where?) takes the Dativ."),
    ("Sie kommt aus [der Schweiz].", "She comes from Switzerland.", "Dativ", "aus always takes the Dativ: die → der."),
    ("Ich danke [dir].", "I thank you.", "Dativ", "danken is a Dativ verb: du → dir."),
    ("Seit [einem Jahr] lerne ich Deutsch.", "I've been learning German for a year.", "Dativ", "seit always takes the Dativ."),
    # ----- Genitiv: possession (of the ...), after wegen/trotz/während/statt -----
    ("Das ist das Auto [meines Vaters].", "That is my father's car.", "Genitiv", "Possession: whose car? Masculine adds -s: meines Vaters."),
    ("Die Farbe [des Hauses] ist rot.", "The colour of the house is red.", "Genitiv", "Possession: the colour of the house. das → des, + -es."),
    ("Wegen [des Regens] bleiben wir zu Hause.", "Because of the rain we're staying at home.", "Genitiv", "wegen takes the Genitiv."),
    ("Trotz [des Wetters] gehen wir spazieren.", "Despite the weather we're going for a walk.", "Genitiv", "trotz takes the Genitiv."),
    ("Während [der Woche] arbeite ich viel.", "During the week I work a lot.", "Genitiv", "während takes the Genitiv: die → der."),
    ("Das Ende [des Films] war traurig.", "The end of the film was sad.", "Genitiv", "Possession: the end of the film. der → des, + -s."),
    ("Der Name [der Straße] ist lang.", "The name of the street is long.", "Genitiv", "Possession: the name of the street. Feminine die → der."),
    ("Statt [eines Autos] kauft er ein Fahrrad.", "Instead of a car he's buying a bike.", "Genitiv", "statt (instead of) takes the Genitiv: ein → eines, + -s."),
    ("Das Zimmer [meiner Schwester] ist groß.", "My sister's room is big.", "Genitiv", "Possession: whose room? meine → meiner."),
    ("Am Anfang [des Jahres] war es kalt.", "At the start of the year it was cold.", "Genitiv", "Possession: the start of the year. das → des, + -es."),
]


def splitPhrase(sentence: str) -> tuple[str, str, str]:
    """"Ich gebe [dem Mann] das Buch." -> ("Ich gebe ", "dem Mann", " das Buch.")"""
    before, _, rest = sentence.partition("[")
    phrase, _, after = rest.partition("]")
    return before, phrase, after
