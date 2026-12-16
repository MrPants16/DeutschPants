"""MySQL connection + helpers.

Connection settings come from environment variables (.env):
  DB_PASS      required - the MySQL root password
  DB_HOST      default 192.168.1.154
  DB_PORT      default 3406
  DB_USER      default root
  DB_DATABASE  default german
"""
import os

import pymysql
import pymysql.cursors


def get_conn():
    """Open a new MySQL connection. Rows come back as dicts, and every
    statement is committed straight away (autocommit)."""
    return pymysql.connect(
        host=os.getenv("DB_HOST", "192.168.1.154"),
        port=int(os.getenv("DB_PORT", "3406")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASS"),
        database=os.getenv("DB_DATABASE", "german"),
        charset="utf8mb4",  # full Unicode, so ä ö ü ß are stored correctly
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
        init_command="SET time_zone = '+00:00'",  # dates are stored in UTC
    )


def query(sql: str, params: tuple = ()) -> list[dict]:
    """Run a SELECT and return every row as a dict."""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            # "or None": with no params, PyMySQL leaves the SQL alone, so a literal
            # % (e.g. LIKE 'abc%') works; with params, write it as %%
            cur.execute(sql, params or None)
            return list(cur.fetchall())
    finally:
        conn.close()


def query_one(sql: str, params: tuple = ()) -> dict | None:
    """Run a SELECT and return the first row as a dict, or None."""
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: tuple = ()) -> tuple[int, int]:
    """Run an INSERT/UPDATE/DELETE. Returns (last insert id, rows affected)."""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params or None)  # see query() for why "or None"
            return cur.lastrowid, cur.rowcount
    finally:
        conn.close()


def init_db():
    """Create the tables (words, der, verbs, case_sentences, app_state) if they don't exist yet."""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            # Sentences
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS words (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    english TEXT NOT NULL,
                    german TEXT NOT NULL,
                    confidence_read DOUBLE NOT NULL DEFAULT 0.5,   -- Sätze quiz (read German)
                    confidence_write DOUBLE NOT NULL DEFAULT 0.5,  -- Übersetzen quiz (write German)
                    confidence_order DOUBLE NOT NULL DEFAULT 0.5,  -- Satzbau quiz (word order)
                    confidence_listen DOUBLE NOT NULL DEFAULT 0.5, -- Hören quiz (listening)
                    date_added DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP  -- UTC
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            # Nouns for the der/die/das quiz
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS der (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    word VARCHAR(100) NOT NULL,
                    article ENUM('der', 'die', 'das') NOT NULL,
                    plural VARCHAR(100) NOT NULL DEFAULT '',       -- '' = no plural (skipped by Plural quiz)
                    confidence DOUBLE NOT NULL DEFAULT 0.5,        -- Genus quiz (der/die/das)
                    confidence_write DOUBLE NOT NULL DEFAULT 0.5,  -- Vokabeln quiz (write the noun)
                    confidence_plural DOUBLE NOT NULL DEFAULT 0.5, -- Plural quiz
                    confidence_case DOUBLE NOT NULL DEFAULT 0.5,   -- Fälle quiz (cases)
                    english VARCHAR(255) NOT NULL DEFAULT ''  -- translation, for future quizzes
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            # Verbs (infinitives ending in -en) for the present tense endings quiz
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS verbs (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    infinitive VARCHAR(100) NOT NULL,
                    english VARCHAR(255) NOT NULL DEFAULT '',  -- e.g. "to make"
                    confidence DOUBLE NOT NULL DEFAULT 0.5
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            # Sentences for the "Welcher Fall?" quiz. The phrase to identify is in
            # [square brackets] inside the sentence, e.g. "Ich gebe [dem Mann] das Buch."
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS case_sentences (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    sentence VARCHAR(255) NOT NULL UNIQUE,
                    english VARCHAR(255) NOT NULL DEFAULT '',
                    grammatical_case ENUM('Nominativ', 'Akkusativ', 'Dativ', 'Genitiv') NOT NULL,
                    reason VARCHAR(255) NOT NULL DEFAULT '',  -- why it's that case, shown after answering
                    confidence DOUBLE NOT NULL DEFAULT 0.5
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            # Small key/value store for app bookkeeping, e.g. the date of the last confidence decay
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS app_state (
                    name VARCHAR(50) PRIMARY KEY,
                    value VARCHAR(255) NOT NULL
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
    finally:
        conn.close()

    # Later changes (new columns, the answers log, level tags) live in migrations.py
    import migrations

    migrations.migrate()
