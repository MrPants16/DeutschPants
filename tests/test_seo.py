"""Being found and shared (seo.py): sitemap, robots.txt, manifest and the <head> tags."""
import re
from pathlib import Path
from types import ModuleType
from xml.etree import ElementTree

from flask.testing import FlaskClient

SITE = "https://de.mrpants.ca"
STATIC = Path(__file__).resolve().parent.parent / "static"


def testSitemapListsEveryPublicPage(client: FlaskClient, appModule: ModuleType) -> None:
    response = client.get("/sitemap.xml")
    assert response.status_code == 200 and response.mimetype == "application/xml"
    root = ElementTree.fromstring(response.data)
    locs = [el.text or "" for el in root.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    assert len(locs) == len(appModule.seo.PUBLIC_PAGES) == len(set(locs))
    assert f"{SITE}/" in locs and f"{SITE}/quizes/animals" in locs and f"{SITE}/grammar" in locs
    # Every address in it is a real page that opens for a guest, and isn't marked noindex
    for loc in locs:
        page = client.get(loc.removeprefix(SITE))
        assert page.status_code == 200, loc
        assert 'name="robots" content="noindex"' not in page.get_data(as_text=True), loc


def testEveryQuizPageIsInTheSitemap(appModule: ModuleType) -> None:
    endpoints = {endpoint for endpoint, _ in appModule.seo.PUBLIC_PAGES}
    assert {info["endpoint"] for info in appModule.QUIZZES.values()} <= endpoints


def testRobotsTxt(client: FlaskClient) -> None:
    text = client.get("/robots.txt").get_data(as_text=True)
    assert "Disallow: /api/" in text and "Disallow: /settings" in text
    assert f"Sitemap: {SITE}/sitemap.xml" in text
    assert "Disallow: /quizes" not in text and "Disallow: /\n" not in text


def testManifestAndIcons(client: FlaskClient) -> None:
    response = client.get("/manifest.webmanifest")
    assert response.mimetype == "application/manifest+json"
    manifest = response.get_json()
    assert manifest["short_name"] == "DeutschPants" and manifest["start_url"] == "/"
    for icon in manifest["icons"]:
        assert client.get(icon["src"]).status_code == 200, icon["src"]
    for name in ("og-image.png", "icon-192.png", "icon-512.png", "apple-touch-icon.png"):
        assert (STATIC / "img" / name).is_file()


def testHeadTags(client: FlaskClient) -> None:
    page = client.get("/quizes/colors").get_data(as_text=True)
    assert f'<link rel="canonical" href="{SITE}/quizes/colors">' in page
    assert '<meta name="description" content="Learn the German colours' in page
    assert '<meta property="og:title" content="Farben | DeutschPants">' in page
    assert re.search(r'<meta property="og:image" content="https://de\.mrpants\.ca/static/img/og-image\.png(\?v=\d+)?">', page)
    assert 'rel="manifest"' in page and "noindex" not in page
    # Every page has a description
    for path in ("/", "/grammar", "/words", "/daily", "/login"):
        assert re.search(r'<meta name="description" content="[^"]{40,}">', client.get(path).get_data(as_text=True)), path


def testAccountPagesAreNoindex(client: FlaskClient) -> None:
    assert 'content="noindex"' in client.get("/login").get_data(as_text=True)
    assert 'content="noindex"' in client.get("/register").get_data(as_text=True)


def testPrivatePagesAndVariantsAreNoindex(client: FlaskClient, loggedIn: FlaskClient) -> None:
    assert 'content="noindex"' in loggedIn.get("/settings").get_data(as_text=True)
    assert 'content="noindex"' in loggedIn.get("/progress").get_data(as_text=True)
    # A page with a query (?card=, ?levels=) points back at the plain address and isn't indexed
    page = client.get("/grammar?levels=A1").get_data(as_text=True)
    assert 'content="noindex"' in page and f'<link rel="canonical" href="{SITE}/grammar">' in page


def testCanonicalUsesThePublicAddress(client: FlaskClient) -> None:
    """A visit on a LAN address or localhost still points search engines at de.mrpants.ca."""
    page = client.get("/", base_url="http://192.168.1.20:5000").get_data(as_text=True)
    assert f'<link rel="canonical" href="{SITE}/">' in page and "192.168" not in page
