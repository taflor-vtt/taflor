"""The plugins pages (/plugins/, /de/plugins/, RG-8): built with the versions they judge
compatibility by, without inline scripts or styles, under a CSP that lets them fetch the
catalogue, and linked from the header. The data side's own tests are in
plugins_catalogue.test.mjs, which this runs with Node where Node is installed. Standard library
only, like the other website tests."""

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

WEBSITE = Path(__file__).resolve().parent.parent
ROOT = WEBSITE.parent
SRC = WEBSITE / "src"
PAGES = {"en": "plugins/index.html", "de": "de/plugins/index.html"}
NGINX_CONF = WEBSITE / "nginx" / "default.conf"


def build(*options):
    """The rendered pages in a temporary dist: ``(dist, process)``."""
    dist = Path(tempfile.mkdtemp())
    process = subprocess.run(
        [
            sys.executable,
            str(WEBSITE / "build_pages.py"),
            str(SRC),
            str(dist),
            "--changelog",
            str(ROOT / "CHANGELOG.md"),
            *options,
        ],
        capture_output=True,
        text=True,
    )
    return dist, process


class Elements(HTMLParser):
    """Every start tag with its attributes, in order."""

    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def elements(html):
    parser = Elements()
    parser.feed(html)
    return parser.tags


class BuiltPagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dist, process = build(
            "--protocol-js",
            str(ROOT / "protocol" / "version.js"),
            "--extensions-py",
            str(ROOT / "server" / "taflor_server" / "extensions.py"),
            "--placeholder",
            "docs",
            "--placeholder",
            "demo",
        )
        if process.returncode:
            raise AssertionError(process.stderr)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dist)

    def page(self, lang):
        return (self.dist / PAGES[lang]).read_text(encoding="utf-8")

    def test_the_versions_come_from_their_sources(self):
        version_js = (ROOT / "protocol" / "version.js").read_text(encoding="utf-8")
        plugin_api = re.search(r'API_VERSION = "([^"]+)"', version_js).group(1)
        protocol = re.search(r"PROTOCOL_VERSION = (\d+);", version_js).group(1)
        release = re.search(
            r"^## (\d+\.\d+\.\d+) ",
            (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"),
            re.M,
        ).group(1)
        for lang in PAGES:
            with self.subTest(lang=lang):
                main = dict(elements(self.page(lang)))["main"]
                self.assertEqual(main["data-plugin-api"], plugin_api)
                self.assertEqual(main["data-protocol"], protocol)
                self.assertEqual(main["data-release"], release)
                self.assertEqual(main["data-index"], "/registry/index.json")
                self.assertNotIn("release:", self.page(lang))

    def test_no_inline_script_or_style(self):
        # The CSP allows scripts and styles from the site's own files only.
        for lang in PAGES:
            for tag, attrs in elements(self.page(lang)):
                with self.subTest(lang=lang, tag=tag):
                    self.assertNotEqual(tag, "style")
                    self.assertNotIn("style", attrs)
                    self.assertFalse(any(name.startswith("on") for name in attrs))
                    if tag == "script":
                        self.assertTrue(attrs.get("src", "").startswith("/assets/"))

    def test_both_languages_have_the_same_controls(self):
        def controls(lang):
            return [
                (tag, attrs.get("id"), attrs.get("name"), attrs.get("value"))
                for tag, attrs in elements(self.page(lang))
                if tag in ("form", "input", "select", "option", "main", "section", "ul")
                or attrs.get("id")
            ]

        self.assertEqual(controls("en"), controls("de"))
        self.assertIn('<html lang="de">', self.page("de"))

    def test_the_page_works_without_javascript_as_a_link(self):
        for lang in PAGES:
            with self.subTest(lang=lang):
                noscript = re.search(
                    r"<noscript>(.*?)</noscript>", self.page(lang), re.S
                )
                self.assertIsNotNone(noscript)
                self.assertIn('href="/registry/index.json"', noscript.group(1))

    def test_the_header_links_the_page(self):
        for name, target in (("en", "/plugins/"), ("de", "/de/plugins/")):
            with self.subTest(name=name):
                header = (SRC / "partials" / f"header-{name}.html").read_text(
                    encoding="utf-8"
                )
                self.assertIn(f'<a href="{target}">Plugins</a>', header)
                self.assertIn(f'<a href="{target}">Plugins</a>', self.page(name))


class PageScriptTests(unittest.TestCase):
    """What page.js shows and how it fills the list (RG-8b)."""

    script = (SRC / "assets" / "plugins" / "page.js").read_text(encoding="utf-8")

    def test_the_install_text_names_the_official_catalogue(self):
        # Fetched from this site, but shown as the address SPEC §10.12 names, whichever host
        # (www, a preview, a mirror) serves the page.
        for lang, page in PAGES.items():
            with self.subTest(lang=lang):
                main = dict(elements((SRC / page).read_text(encoding="utf-8")))["main"]
                self.assertEqual(
                    main["data-catalogue"], "https://taflor.org/registry/index.json"
                )
        self.assertIn("TEXT.installPlugin(code(catalogueUrl))", self.script)
        self.assertNotIn("installPlugin(code(indexUrl))", self.script)

    def test_the_tiles_are_not_spread_into_one_call(self):
        self.assertNotRegex(self.script, r"replaceChildren\(\.\.\.\w+\.map\(")
        self.assertIn(
            "appendEach(document.createDocumentFragment(), shown, tile)", self.script
        )

    def test_no_pictures_and_no_server_extensions(self):
        # The registry's index carries no icons or screenshots, and lists no server extensions
        # (RS-4): every listing shows its first letter, and the page offers no extension filter.
        self.assertNotIn('"img"', self.script)
        self.assertNotIn('"extension"', self.script)
        for lang, page in PAGES.items():
            with self.subTest(lang=lang):
                html = (SRC / page).read_text(encoding="utf-8")
                self.assertNotIn('value="extension"', html)
                self.assertNotIn("server-api", html)
                self.assertNotIn("<img", html)

    def test_the_yes_and_no_of_a_version_match(self):
        self.assertIn('yes: "works",\n    no: "doesn\'t",', self.script)
        self.assertIn('yes: "passt",\n    no: "passt nicht",', self.script)


class SummaryTests(unittest.TestCase):
    def test_no_heading_inside_a_summary(self):
        # A summary's children are presentational in some screen readers: the filters' heading
        # stands before the fold.
        for lang, page in PAGES.items():
            html = (SRC / page).read_text(encoding="utf-8")
            with self.subTest(lang=lang):
                for summary in re.findall(r"<summary[^>]*>(.*?)</summary>", html, re.S):
                    self.assertNotRegex(summary, r"<h[1-6]")
                self.assertRegex(
                    html,
                    r'<h2 id="filters-title">[^<]+</h2>\s*<details id="filter-box">',
                )


class MarkerTests(unittest.TestCase):
    def test_a_version_marker_without_its_option_stops_the_build(self):
        dist, process = build()
        shutil.rmtree(dist)
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("release: ", process.stderr)


class CspTests(unittest.TestCase):
    def test_the_pages_may_fetch_from_this_site_only(self):
        conf = NGINX_CONF.read_text(encoding="utf-8")
        for location in ("/plugins/", "/de/plugins/"):
            with self.subTest(location=location):
                block = re.search(
                    rf"location {re.escape(location)} \{{(.*?)\n    \}}", conf, re.S
                )
                self.assertIsNotNone(block, location)
                csp = re.search(
                    r'Content-Security-Policy "([^"]+)"', block.group(1)
                ).group(1)
                directives = dict(
                    part.strip().split(" ", 1)
                    for part in csp.split(";")
                    if part.strip()
                )
                self.assertEqual(directives["default-src"], "'none'")
                self.assertEqual(directives["script-src"], "'self'")
                self.assertEqual(directives["style-src"], "'self'")
                self.assertEqual(directives["connect-src"], "'self'")
                self.assertNotIn("unsafe", csp)


@unittest.skipUnless(shutil.which("node"), "needs Node")
class CatalogueLogicTests(unittest.TestCase):
    def test_node_tests(self):
        process = subprocess.run(
            [
                "node",
                "--test",
                str(Path(__file__).with_name("plugins_catalogue.test.mjs")),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)


if __name__ == "__main__":
    unittest.main()
