"""MySQL connection + helpers.

Connection settings come from environment variables (.env):
  DB_PASS      required - the MySQL root password
  DB_HOST      default 192.168.1.154
  DB_PORT      default 3406
  DB_USER      default root
  DB_DATABASE  default german
"""
import os
from typing import Any

import pymysql
import pymysql.connections
import pymysql.cursors
from flask import Flask, g, has_app_context

# One row from a SELECT: column name -> value (str, int, float, datetime, None, ...)
Row = dict[str, Any]
# Values for the %s placeholders
Params = tuple[Any, ...]


def getConn() -> pymysql.connections.Connection:
    """Open a new MySQL connection. Rows come back as dicts, and every
    statement is committed straight away (autocommit)."""
    return pymysql.connect(
        host=os.getenv("DB_HOST", "192.168.1.154"),
        port=int(os.getenv("DB_PORT", "3406")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASS", ""),
        database=os.getenv("DB_DATABASE", "german"),
        charset="utf8mb4",  # full Unicode, so ä ö ü ß are stored correctly
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
        init_command="SET time_zone = '+00:00'",  # dates are stored in UTC
    )


# During a request every query shares one connection (opened on the first query, closed
# when the request ends), so a page doesn't connect to MySQL again for every query.
# Outside a request (app start-up, migrations.py on the command line) each query gets its own.

def requestConnection() -> tuple[pymysql.connections.Connection, bool]:
    """(connection, shared). Shared ones belong to the current request: don't close them."""
    if not has_app_context():
        return getConn(), False
    conn = g.get("dbConn")
    if conn is None or not conn.open:
        conn = g.dbConn = getConn()
    return conn, True


def dropRequestConnection() -> None:
    """Close the request's connection (if any): when the request ends, or after it broke."""
    conn = g.pop("dbConn", None)
    if conn is not None and conn.open:
        try:
            conn.close()
        except pymysql.err.Error:
            pass  # it was already broken


def closeRequestConnection(exception: BaseException | None = None) -> None:
    dropRequestConnection()


def initApp(app: Flask) -> None:
    """Close each request's connection when the request ends."""
    app.teardown_appcontext(closeRequestConnection)


def run(sql: str, params: Params, fetch: bool) -> tuple[list[Row], int, int]:
    """Run one statement: (rows if fetch, last insert id, rows affected)."""
    conn, shared = requestConnection()
    try:
        with conn.cursor() as cur:
            # "or None": with no params, PyMySQL leaves the SQL alone, so a literal
            # % (e.g. LIKE 'abc%') works; with params, write it as %%
            cur.execute(sql, params or None)
            rows: list[Row] = list(cur.fetchall()) if fetch else []  # type: ignore[arg-type]  # DictCursor
            return rows, cur.lastrowid, cur.rowcount
    except pymysql.err.OperationalError:
        # Lost connection, server restarted, ...: the next query opens a fresh one
        if shared:
            dropRequestConnection()
        raise
    finally:
        if not shared:
            conn.close()


def query(sql: str, params: Params = ()) -> list[Row]:
    """Run a SELECT and return every row as a dict."""
    return run(sql, params, fetch=True)[0]


def queryOne(sql: str, params: Params = ()) -> Row | None:
    """Run a SELECT and return the first row as a dict, or None."""
    rows = query(sql, params)
    return rows[0] if rows else None


def queryCount(sql: str, params: Params = ()) -> int:
    """Run a SELECT COUNT(*) AS n ... (or any query with one row and an n column) and return n."""
    row = queryOne(sql, params)
    return int(row["n"]) if row and row["n"] is not None else 0


def execute(sql: str, params: Params = ()) -> tuple[int, int]:
    """Run an INSERT/UPDATE/DELETE. Returns (last insert id, rows affected)."""
    _, lastId, affected = run(sql, params, fetch=False)
    return lastId, affected


def initDb() -> None:
    """Create the tables (words, der, verbs, case_sentences, app_state) if they don't exist yet."""
    conn = getConn()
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
