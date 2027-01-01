"""Being found and shared: sitemap.xml, robots.txt, the web app manifest, and the
description / canonical link / link-preview (Open Graph) tags in every page's <head>.

SITE_URL (.env) is the public address, default https://de.mrpants.ca. Canonical links,
the sitemap and link previews always use it, whatever address a request came in on
(a LAN IP, localhost), so search engines only ever see the real one.
"""
import os
from typing import Any

from flask import Blueprint, Response, jsonify, request, url_for
from flask.typing import ResponseReturnValue

bp = Blueprint("seo", __name__)

SITE_URL: str = os.getenv("SITE_URL", "https://de.mrpants.ca").rstrip("/")
SITE_NAME = "DeutschPants"
DEFAULT_DESCRIPTION = ("Learn German for free: flash-card quizzes for articles, verbs, plurals, cases, "
                       "word order, listening, colours, animals, numbers and times, from A1 to B2.")

# Pages worth finding in a search engine: (endpoint, description). These go in the
# sitemap. Every other page keeps DEFAULT_DESCRIPTION and, if it's in NOINDEX_ENDPOINTS,
# asks search engines to leave it out.
PUBLIC_PAGES: list[tuple[str, str]] = [
    ("index", DEFAULT_DESCRIPTION),
    ("daily", "Heute lernen: a short daily German session, 10 cards mixed from every quiz, "
              "your weakest cards first."),
    ("grammar", "German grammar cheat sheets from A1 to B2: articles, cases, word order, "
                "Perfekt, Konjunktiv II and more, with examples."),
    ("translator", "Translate between German and English."),
    ("allWords", "Every German word and sentence on DeutschPants, by level (A1 to B2)."),
    ("quizSentences", "Read German sentences and check the English: a German reading quiz."),
    ("quizDer", "Der, die or das? Practise the gender of German nouns."),
    ("quizVerbs", "Practise German present tense verb endings for ich, du, er/sie/es and more."),
    ("quizTranslate", "Write English sentences in German and get them checked."),
    ("quizNouns", "German vocabulary quiz: read the English noun and write it in German."),
    ("quizOrder", "Satzbau: put the shuffled German words in the right order."),
    ("quizListen", "German listening practice: hear a sentence and type what you hear."),
    ("quizPlural", "Practise German plurals: Katze - Katzen, Kind - Kinder, Auto - Autos."),
    ("quizCases", "Nominativ, Akkusativ or Dativ? Pick the right German article for each case."),
    ("quizWhichCase", "Welcher Fall? Spot which German case a phrase is in."),
    ("quizNumbers", "Write German numbers and clock times in words: einundzwanzig, halb drei."),
    ("quizColors", "Learn the German colours: see a colour and write its name, from Blau to Dunkeltürkis."),
    ("quizAnimals", "Learn German animal names with der, die or das, from der Hund to das Eichhörnchen."),
]
PAGE_DESCRIPTIONS: dict[str, str] = dict(PUBLIC_PAGES)

# Personal or account pages: nothing for a search engine there
NOINDEX_ENDPOINTS = {"progress", "settings", "accounts.login", "accounts.register"}


def absoluteUrl(path: str) -> str:
    """A path on the public site as a full URL: "/grammar" -> "https://de.mrpants.ca/grammar"."""
    return SITE_URL + path


@bp.app_context_processor
def pageMeta() -> dict[str, Any]:
    """What base.html puts in <head>: description, canonical URL, whether to index the page,
    and the link-preview picture."""
    endpoint = request.endpoint or ""
    # A specific card (?card=), a Heute lernen step (?daily=1) etc. is the same page:
    # the canonical link points at the plain address, and the variants aren't indexed
    return {"meta": {
        "description": PAGE_DESCRIPTIONS.get(endpoint, DEFAULT_DESCRIPTION),
        "canonical": absoluteUrl(request.path),
        "noindex": endpoint in NOINDEX_ENDPOINTS or bool(request.args) or request.blueprint == "seo",
        "image": absoluteUrl(url_for("static", filename="img/og-image.png")),
        "siteName": SITE_NAME,
    }}


@bp.route("/robots.txt")
def robotsTxt() -> ResponseReturnValue:
    """Crawl the pages, skip the APIs and account actions, and here's the sitemap."""
    lines = [
        "User-agent: *",
        "Disallow: /api/",
        "Disallow: /account/",
        "Disallow: /daily/",  # start / next / skip / stop: session steps, not pages
        "Disallow: /progress",
        "Disallow: /settings",
        "Disallow: /login",
        "Disallow: /register",
        "Disallow: /logout",
        "",
        f"Sitemap: {absoluteUrl('/sitemap.xml')}",
    ]
    return Response("\n".join(lines) + "\n", mimetype="text/plain")


@bp.route("/sitemap.xml")
def sitemapXml() -> ResponseReturnValue:
    """Every public page (PUBLIC_PAGES), with its public address."""
    urls = "".join(f"  <url><loc>{absoluteUrl(url_for(endpoint))}</loc></url>\n" for endpoint, _ in PUBLIC_PAGES)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + urls + "</urlset>\n")
    return Response(xml, mimetype="application/xml")


@bp.route("/manifest.webmanifest")
def webManifest() -> ResponseReturnValue:
    """Lets phones "Add to Home Screen" with a proper name, icon and colours."""
    response = jsonify({
        "name": "DeutschPants: learn German",
        "short_name": SITE_NAME,
        "description": DEFAULT_DESCRIPTION,
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#1e1e1e",
        "theme_color": "#000000",
        "lang": "en",
        "icons": [
            {"src": url_for("static", filename="img/icon-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": url_for("static", filename="img/icon-512.png"), "sizes": "512x512", "type": "image/png"},
            {"src": url_for("static", filename="favicon.svg"), "sizes": "any", "type": "image/svg+xml"},
        ],
    })
    response.mimetype = "application/manifest+json"
    return response
