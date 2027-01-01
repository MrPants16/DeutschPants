# DeutschPants

A small website for learning German: flash-card quizzes (sentences, der/die/das, verbs,
plurals, cases, word order, listening, colours, animals, numbers and times), a daily 10-card session
("Heute lernen"), progress charts, grammar cheat sheets from A1 to B2 and a DeepL translator.
Anyone can practise; an account saves your confidence for every card.

Built with Flask, MySQL/MariaDB (PyMySQL) and plain JavaScript.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # or write .env by hand, see below
python migrations.py   # creates the tables and adds the starter content
python app.py          # development server on http://127.0.0.1:5000
```

The app also creates and updates its tables when it starts, so `python migrations.py` is optional.
It's still a handy check that the database settings work.

## Settings (`.env`)

`.env` is in `.gitignore`: never commit it.

| Variable | Needed | What it does |
| --- | --- | --- |
| `SECRET_KEY` | **yes** | Signs the login cookie. A long random string (`python -c "import secrets; print(secrets.token_hex(32))"`). Changing it logs everyone out. The app refuses to start without it. |
| `DB_PASS` | yes | MySQL password. |
| `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_DATABASE` | no | Where MySQL is (defaults are in `db.py`; database `german`). |
| `DEEPL_KEY` | for checking | DeepL API key. Used by the translator and to check answers that aren't an exact match. Without DeepL, exact answers still work. |
| `SESSION_COOKIE_SECURE` | no | `auto` (default): the login cookie is HTTPS-only when the request came in over HTTPS, so logging in over plain `http://` on your LAN still works. `1`: always HTTPS-only. `0`: never. |
| `SITE_URL` | no | The public address, default `https://de.mrpants.ca` (no trailing slash). Canonical links, `sitemap.xml`, `robots.txt` and link previews always use it. |
| `TRUSTED_PROXIES` | no | Number of reverse proxies in front of the app (nginx, Caddy, Cloudflare Tunnel, ...). Set it to `1` behind one proxy, so the app sees the visitor's real IP and HTTPS. Leave it at `0` when people connect to gunicorn directly: the headers could be faked. |

DeepL limits live in `app.py`: `DEEPL_CHARS_PER_DAY` (each account, or each IP for guests) and
`DEEPL_CHARS_PER_DAY_SITE` (everyone together; keep it under your DeepL plan). Checked answers
are cached for 180 days, so the same answer never costs twice.

## Running in production

```bash
gunicorn -w 3 -b 0.0.0.0:8000 app:app
```

Put it behind HTTPS (a reverse proxy, with `TRUSTED_PROXIES=1`). Several workers are fine:
the daily confidence decay is claimed by one worker through the database.

## Being found and shared

`seo.py` serves what search engines and link previews look for:

- **`/sitemap.xml`**: every public page (the home page, Heute lernen, Grammatik, Alle Wörter,
  every quiz). Add a new page to `PUBLIC_PAGES` with a one-line description.
- **`/robots.txt`**: crawl the pages, skip `/api/`, account actions and personal pages.
- **`<head>` tags** on every page: description, canonical link, Open Graph / Twitter link
  previews with `static/img/og-image.png`, and `noindex` on login, sign-up, settings,
  Fortschritt and any address with `?...`.
- **`/manifest.webmanifest`** and icons (`static/img/icon-*.png`, `apple-touch-icon.png`):
  "Add to Home Screen" on phones.

Once it's live on HTTPS at de.mrpants.ca:

1. [Google Search Console](https://search.google.com/search-console): add the domain, verify it
   with the DNS TXT record it gives you, then submit `https://de.mrpants.ca/sitemap.xml`.
2. [Bing Webmaster Tools](https://www.bing.com/webmasters): import from Search Console (this
   also covers DuckDuckGo and Yahoo, which use Bing's index).
3. Check a link preview by pasting the address into a chat, or with
   [opengraph.xyz](https://www.opengraph.xyz/).
4. Link to it from places people already look: your GitHub profile and repository "Website"
   field, mrpants.ca, and anywhere you share German-learning tips.

## Moving data from before accounts existed

Progress saved before accounts were added belongs to nobody. Sign up on the site, then:

```bash
python migrations.py claim-old-data <username>
```

This works once. After that it refuses, so nobody's data is moved twice.

## Tests and type checks

```bash
pip install -r requirements-dev.txt
pytest                 # tests without a database run; the others are skipped
mypy                   # settings in mypy.ini: every function must have type hints
```

To run every test, make an **empty, separate** database and point `TEST_DB_DATABASE` at it.
The tests create and delete accounts, and they wipe the rate-limit, DeepL usage and
translation cache tables:

```sql
CREATE DATABASE german_test CHARACTER SET utf8mb4;
```

```bash
TEST_DB_DATABASE=german_test pytest
```

The other `DB_*` settings come from `.env`. `TEST_DB_HOST`, `TEST_DB_USER` etc. override them.
The tests refuse to run if `TEST_DB_DATABASE` is the same as `DB_DATABASE`. DeepL is
replaced by a fake, so the tests never use your DeepL characters.

## Code layout

| File | What's in it |
| --- | --- |
| `app.py` | Routes for every page and quiz, the card picker, Heute lernen, progress, settings, DeepL, security headers |
| `seo.py` | sitemap.xml, robots.txt, the web app manifest and the description / canonical / link-preview tags |
| `accounts.py` | Sign-up, login, logout, CSRF, rate limiting, the Konto actions (email, password, export, delete) |
| `db.py` | MySQL connection (one per request) and the `query` / `queryOne` / `queryCount` / `execute` helpers |
| `migrations.py` | Schema changes, applied once each, in order |
| `german.py` | German helpers: numbers and times in words, answer normalising, sentence splitting |
| `content_seed.py` | Starter words, nouns, verbs and case sentences (A1 to B2) |
| `templates/`, `static/` | Jinja pages and partials, CSS, one JS file per quiz (`base.js` wires up `data-action` buttons) |
| `static/img/animals/` | Tiere pictures (Twemoji, CC-BY 4.0: credit on the Tiere page; see `CREDITS.txt` there to swap in photos) |
| `tests/` | pytest suite |

Code style: functions and variables are camelCase, classes TitleCase, constants UPPER_CASE.
Database columns, JSON keys and form fields stay snake_case. Pages contain no inline
JavaScript (the Content Security Policy allows scripts from the site's own files only).
Buttons use `data-action="functionName"` instead of `onclick`.
