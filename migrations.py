"""Database changes, applied in order. Safe to run any number of times:
every step checks whether it's already been done.

They run automatically when the app starts (db.initDb() calls migrate()),
or by hand on the server:

    docker compose exec web python migrations.py

One-off, after you've signed up on the site: move the progress from before accounts
existed (confidences, answers, settings) to your account:

    docker compose exec web python migrations.py claim-old-data <your username>
"""
from db import execute, query, queryCount, queryOne

LEVELS = ("A1", "A2", "B1", "B2")  # same as LEVELS in app.py

# Sentences already in the words table that are A2 (everything else starts as A1)
A2_SENTENCES = [
    "Ich habe gestern einen Film gesehen.",
    "Wir sind letztes Jahr nach Berlin gefahren.",
    "Hast du schon gegessen?",
    "Ich lerne Deutsch, weil ich in Deutschland arbeiten möchte.",
    "Ich glaube, dass es morgen regnet.",
    "Wenn ich Zeit habe, gehe ich ins Kino.",
    "Mein Bruder ist älter als ich.",
    "Kannst du mir bitte das Salz geben?",
    "Ich interessiere mich für Musik.",
    "Wir treffen uns um acht Uhr vor dem Kino.",
    "Ich habe meinen Schlüssel vergessen.",
    "Sie ist gestern nach Hause gekommen.",
    "Ich fühle mich heute nicht gut.",
    "Der Arzt hat gesagt, dass ich im Bett bleiben soll.",
    "Ich möchte ein Zimmer für zwei Nächte reservieren.",
    "Könnten Sie das bitte wiederholen?",
    "Ich war noch nie in Österreich.",
    "Wir haben im Urlaub viel fotografiert.",
    "Ich stehe jeden Morgen um sechs Uhr auf.",
    "Es ist zu kalt, um draußen zu sitzen.",
    "Ich weiß nicht, wo der Bahnhof ist.",
    "Am Wochenende besuche ich meine Großeltern.",
    "Die Jacke gefällt mir sehr gut.",
    "Ich habe keine Lust, heute zu kochen.",
    "Er hat mir ein Geschenk gegeben.",
    "Wir müssen den Zug um neun Uhr nehmen.",
    "Ich warte seit zwanzig Minuten auf den Bus.",
    "Wie lange dauert die Fahrt nach München?",
    "Ich ziehe mich schnell an.",
    "Kannst du mich vom Bahnhof abholen?",
    "Wie war dein Wochenende?",
]


def columnExists(table: str, column: str) -> bool:
    return queryCount(
        "SELECT COUNT(*) AS n FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s",
        (table, column),
    ) > 0


def columnType(table: str, column: str) -> str:
    """e.g. "enum('a1','a2','b1')" (lowercase, as MySQL reports it)."""
    row = queryOne(
        "SELECT COLUMN_TYPE AS t FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s",
        (table, column),
    )
    return row["t"].lower() if row else ""


def addColumn(table: str, column: str, definition: str) -> None:
    if not columnExists(table, column):
        execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def stepDone(name: str) -> bool:
    return queryOne("SELECT value FROM app_state WHERE name = %s", (f"migration:{name}",)) is not None


def markDone(name: str) -> None:
    execute("INSERT IGNORE INTO app_state (name, value) VALUES (%s, 'done')", (f"migration:{name}",))


def migrate() -> None:
    # 1. Level tags (A1 / A2 / B1) on everything you can study
    levelType = "ENUM(" + ", ".join(f"'{lvl}'" for lvl in LEVELS) + ") NOT NULL DEFAULT 'A1'"
    for table in ("words", "der", "verbs", "case_sentences"):
        addColumn(table, "level", levelType)
        # A level added to LEVELS later (e.g. B2): widen the column's allowed values
        if columnType(table, "level") != levelType.split(" NOT NULL")[0].lower().replace(", ", ","):
            execute(f"ALTER TABLE {table} MODIFY COLUMN level {levelType}")

    # 2. A log of every answer, for the progress page, streaks and the mistakes review
    execute(
        """
        CREATE TABLE IF NOT EXISTS answers (
            id INT AUTO_INCREMENT PRIMARY KEY,
            quiz VARCHAR(30) NOT NULL,       -- e.g. "der", "order", "which_case"
            card_id INT NULL,                -- row id in that quiz's table (NULL for Zahlen)
            correct TINYINT(1) NOT NULL,
            answered_at DATETIME NOT NULL,   -- UTC
            INDEX idx_answered_at (answered_at)
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """
    )

    # 3. One-off: tag the content that's already there with its level
    if not stepDone("tag_levels"):
        for sentence in A2_SENTENCES:
            execute("UPDATE words SET level = 'A2' WHERE german = %s", (sentence,))
        execute("UPDATE case_sentences SET level = 'A2' WHERE grammatical_case = 'Genitiv'")
        markDone("tag_levels")

    # 4. Accounts. The content tables stay shared; everything personal is per user.
    #    Usernames are ASCII only and compared byte-for-byte (ascii_bin), so look-alike
    #    names can't sneak in. Deleting a user deletes all their rows (ON DELETE CASCADE).
    execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INT AUTO_INCREMENT PRIMARY KEY,
            username VARCHAR(30) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
            password_hash VARCHAR(255) NOT NULL,        -- werkzeug scrypt hash, never the password
            session_version INT NOT NULL DEFAULT 0,     -- +1 logs out every device
            created_at DATETIME NOT NULL                -- UTC
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """
    )
    # One row per card a user has answered; no row = never answered (counts as 0.5).
    # quiz is a key from QUIZZES in app.py, e.g. "sentences", "translate", "der".
    execute(
        """
        CREATE TABLE IF NOT EXISTS user_progress (
            user_id INT NOT NULL,
            quiz VARCHAR(20) CHARACTER SET ascii NOT NULL,
            card_id INT NOT NULL,
            confidence DOUBLE NOT NULL,
            PRIMARY KEY (user_id, quiz, card_id),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
        """
    )
    execute(
        """
        CREATE TABLE IF NOT EXISTS user_settings (
            user_id INT NOT NULL,
            name VARCHAR(30) CHARACTER SET ascii NOT NULL,
            value VARCHAR(255) NOT NULL,
            PRIMARY KEY (user_id, name),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """
    )
    # Recent login/sign-up attempts, only to slow down password guessing.
    # The IP is stored as a keyed hash (never the IP itself) and rows are deleted after a day.
    execute(
        """
        CREATE TABLE IF NOT EXISTS login_attempts (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            kind VARCHAR(10) CHARACTER SET ascii NOT NULL,   -- "login" (failed) or "register"
            username VARCHAR(30) CHARACTER SET ascii NULL,
            ip_hash CHAR(64) CHARACTER SET ascii NOT NULL,
            attempted_at DATETIME NOT NULL,                  -- UTC
            INDEX idx_attempts (kind, attempted_at)
        )
        """
    )
    # Answers belong to a user. Old answers stay NULL until claimed (see claimLegacyData).
    addColumn("answers", "user_id", "INT NULL AFTER id")
    if not constraintExists("answers", "fk_answers_user"):
        execute(
            "ALTER TABLE answers ADD CONSTRAINT fk_answers_user "
            "FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE"
        )

    # 5. One-off: more A2, B1 and B2 content (content_seed.py). Runs once, so a card
    #    removed later doesn't come back; anything already there is skipped.
    if not stepDone("seed_content_a2_b2"):
        seedContent()
        markDone("seed_content_a2_b2")

    # 6. Optional email on accounts (you still log in with your username).
    #    Not unique: nobody can find out whether an email already has an account.
    addColumn("users", "email", "VARCHAR(254) CHARACTER SET utf8mb4 NULL AFTER username")

    # 7. DeepL: characters sent in the last day (for the limits in app.py), and saved
    #    quiz-check translations so the same text is never sent twice. The cache key is a
    #    hash of the text; nothing in it is linked to a user. Both are cleaned up daily.
    execute(
        """
        CREATE TABLE IF NOT EXISTS deepl_usage (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NULL,                                -- NULL for guests
            ip_hash CHAR(64) CHARACTER SET ascii NOT NULL,   -- keyed hash, never the IP itself
            chars INT NOT NULL,
            used_at DATETIME NOT NULL,                       -- UTC
            INDEX idx_usage_time (used_at),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
        """
    )
    execute(
        """
        CREATE TABLE IF NOT EXISTS translation_cache (
            direction CHAR(5) CHARACTER SET ascii NOT NULL,      -- "en-de" or "de-en"
            source_hash CHAR(64) CHARACTER SET ascii NOT NULL,   -- sha256 of the text sent
            translation TEXT NOT NULL,
            created_at DATETIME NOT NULL,                        -- UTC
            PRIMARY KEY (direction, source_hash),
            INDEX idx_cache_time (created_at)
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """
    )

    # 8. One-off: more "Welcher Fall?" sentences (content_seed.CASE_SENTENCES_MORE)
    if not stepDone("seed_case_sentences_more"):
        import content_seed as c

        insertCaseSentences(c.CASE_SENTENCES_MORE)
        markDone("seed_case_sentences_more")

    # 9. Farben quiz: a colour on the card, type its German name
    execute(
        f"""
        CREATE TABLE IF NOT EXISTS colors (
            id INT AUTO_INCREMENT PRIMARY KEY,
            german VARCHAR(50) NOT NULL UNIQUE,              -- the answer shown, e.g. "Blau"
            alternatives VARCHAR(255) NOT NULL DEFAULT '',   -- other accepted answers, comma separated
            english VARCHAR(50) NOT NULL DEFAULT '',
            hex CHAR(7) CHARACTER SET ascii NOT NULL,        -- colour on the card, e.g. "#0078D5"
            level {levelType}
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """
    )
    if not stepDone("seed_colors"):
        import content_seed as c

        for german, alternatives, english, hexColor, level in c.COLORS:
            execute(  # german is UNIQUE, so IGNORE skips ones already there
                "INSERT IGNORE INTO colors (german, alternatives, english, hex, level) VALUES (%s, %s, %s, %s, %s)",
                (german, alternatives, english, hexColor, level),
            )
        markDone("seed_colors")
    # One-off: the first colours were soft designer shades; use the standard colours instead
    if not stepDone("color_hex_standard"):
        import content_seed as c

        for german, _, _, hexColor, _ in c.COLORS:
            execute("UPDATE colors SET hex = %s WHERE german = %s", (hexColor, german))
        markDone("color_hex_standard")
    # One-off: B1/B2 shades, hellblau, dunkelgrün, ... (content_seed.COLORS_SHADES)
    if not stepDone("seed_colors_shades"):
        import content_seed as c

        for german, alternatives, english, hexColor, level in c.COLORS_SHADES:
            execute(
                "INSERT IGNORE INTO colors (german, alternatives, english, hex, level) VALUES (%s, %s, %s, %s, %s)",
                (german, alternatives, english, hexColor, level),
            )
        markDone("seed_colors_shades")

    # 10. Tiere quiz: a picture of an animal, type its German name (with or without the article)
    execute(
        f"""
        CREATE TABLE IF NOT EXISTS animals (
            id INT AUTO_INCREMENT PRIMARY KEY,
            word VARCHAR(50) NOT NULL UNIQUE,                -- e.g. "Hund"
            article ENUM('der', 'die', 'das') NOT NULL,
            alternatives VARCHAR(255) NOT NULL DEFAULT '',   -- other accepted answers, e.g. "das Kaninchen"
            english VARCHAR(50) NOT NULL DEFAULT '',
            image VARCHAR(100) CHARACTER SET ascii NOT NULL, -- file in static/img/animals/
            level {levelType}
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """
    )
    if not stepDone("seed_animals"):
        import content_seed as c

        for word, article, alternatives, english, image, level in c.ANIMALS:
            execute(  # word is UNIQUE, so IGNORE skips ones already there
                "INSERT IGNORE INTO animals (word, article, alternatives, english, image, level) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (word, article, alternatives, english.capitalize(), image, level),
            )
        markDone("seed_animals")


def insertCaseSentences(rows: list[tuple[str, str, str, str, str]]) -> None:
    for sentence, english, case, reason, level in rows:
        execute(  # sentence is UNIQUE, so IGNORE skips ones already there
            "INSERT IGNORE INTO case_sentences (sentence, english, grammatical_case, reason, level) "
            "VALUES (%s, %s, %s, %s, %s)",
            (sentence, english, case, reason, level),
        )


def seedContent() -> None:
    import content_seed as c

    have = {r["german"] for r in query("SELECT german FROM words")}
    for german, english, level in c.SENTENCES:
        if german not in have:
            execute("INSERT INTO words (english, german, level) VALUES (%s, %s, %s)", (english, german, level))
    have = {r["word"] for r in query("SELECT word FROM der")}
    for word, article, plural, english, level in c.NOUNS:
        if word not in have:
            execute("INSERT INTO der (word, article, plural, english, level) VALUES (%s, %s, %s, %s, %s)",
                    (word, article, plural, english, level))
    have = {r["infinitive"] for r in query("SELECT infinitive FROM verbs")}
    for infinitive, english, level in c.VERBS:
        if infinitive not in have:
            execute("INSERT INTO verbs (infinitive, english, level) VALUES (%s, %s, %s)", (infinitive, english, level))
    insertCaseSentences(c.CASE_SENTENCES)


def constraintExists(table: str, name: str) -> bool:
    return queryCount(
        "SELECT COUNT(*) AS n FROM information_schema.TABLE_CONSTRAINTS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND CONSTRAINT_NAME = %s",
        (table, name),
    ) > 0


# Before accounts, every confidence lived in a column of the content tables.
# (table, old column, quiz key in user_progress)
LEGACY_CONFIDENCE = [
    ("words", "confidence_read", "sentences"),
    ("words", "confidence_write", "translate"),
    ("words", "confidence_order", "order"),
    ("words", "confidence_listen", "listen"),
    ("der", "confidence", "der"),
    ("der", "confidence_write", "nouns"),
    ("der", "confidence_plural", "plural"),
    ("der", "confidence_case", "cases"),
    ("verbs", "confidence", "verbs"),
    ("case_sentences", "confidence", "which_case"),
]


def claimLegacyData(userId: int) -> bool:
    """One-off: give the pre-accounts progress (confidences, settings, answers) to this
    user. Runs at most once ever (for one account); returns True if it ran now.
    The old confidence columns are left in place as a backup."""
    # Claim the step first, so two workers can't both run it
    _, claimed = execute("INSERT IGNORE INTO app_state (name, value) VALUES ('migration:claim_legacy', %s)",
                         (str(userId),))
    if not claimed:
        return False
    for table, column, quiz in LEGACY_CONFIDENCE:
        if columnExists(table, column):
            # 0.5 is the default, so those rows mean "never answered" and aren't copied
            execute(
                f"INSERT IGNORE INTO user_progress (user_id, quiz, card_id, confidence) "
                f"SELECT %s, %s, id, {column} FROM {table} WHERE {column} <> 0.5",
                (userId, quiz),
            )
    for row in query("SELECT name, value FROM app_state WHERE name LIKE 'setting:%%'"):
        execute("INSERT IGNORE INTO user_settings (user_id, name, value) VALUES (%s, %s, %s)",
                (userId, row["name"].split(":", 1)[1], row["value"]))
    execute("UPDATE answers SET user_id = %s WHERE user_id IS NULL", (userId,))
    return True


if __name__ == "__main__":
    import sys

    from dotenv import load_dotenv

    load_dotenv()
    import db

    db.initDb()  # creates the base tables, then runs migrate()
    print("migrations applied")
    for table in ("words", "der", "verbs", "case_sentences"):
        counts = {r["level"]: r["n"] for r in query(f"SELECT level, COUNT(*) AS n FROM {table} GROUP BY level")}
        print(f"  {table}: {counts}")

    if len(sys.argv) == 3 and sys.argv[1] == "claim-old-data":
        username = sys.argv[2].strip().lower()
        user = queryOne("SELECT id FROM users WHERE username = %s", (username,))
        if user is None:
            sys.exit(f"no account called {username!r}: sign up on the site first")
        done = queryOne("SELECT value FROM app_state WHERE name = 'migration:claim_legacy'")
        if done:
            sys.exit(f"the old data was already moved (to account id {done['value']}); nothing changed")
        claimLegacyData(user["id"])
        userId: int = user["id"]

        def countRows(table: str) -> int:
            return queryCount(f"SELECT COUNT(*) AS n FROM {table} WHERE user_id = %s", (userId,))

        print(f"old data moved to {username}: {countRows('user_progress')} confidences, "
              f"{countRows('answers')} answers, {countRows('user_settings')} settings")
    elif len(sys.argv) > 1:
        sys.exit("usage: python migrations.py [claim-old-data <username>]")
