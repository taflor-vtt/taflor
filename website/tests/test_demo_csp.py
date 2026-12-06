"""The demo's CSP (website/nginx/default.conf, ``location /demo/``) allows the
inline import map of website/demo/index.html by its sha256. A change to the
map without a new hash would leave the demo blank: the browser blocks the map,
and with it every module. This test keeps the two together (S4-F6)."""

import base64
import hashlib
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

WEBSITE = Path(__file__).resolve().parent.parent
DEMO_PAGE = WEBSITE / "demo" / "index.html"
NGINX_CONF = WEBSITE / "nginx" / "default.conf"


class InlineScripts(HTMLParser):
    """The text of every ``<script>`` without ``src``, exactly as the browser
    hashes it."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.scripts = []
        self._current = None

    def handle_starttag(self, tag, attrs):
        if tag == "script" and "src" not in dict(attrs):
            self._current = []

    def handle_data(self, data):
        if self._current is not None:
            self._current.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._current is not None:
            self.scripts.append("".join(self._current))
            self._current = None


def inline_script_hashes(html):
    """The CSP sources (``'sha256-…'``) of the inline scripts of ``html``."""
    parser = InlineScripts()
    parser.feed(html)
    parser.close()
    digests = (hashlib.sha256(script.encode()).digest() for script in parser.scripts)
    return [f"'sha256-{base64.b64encode(digest).decode()}'" for digest in digests]


def location_block(conf, location):
    """The directives of the nginx ``location`` block (a prefix location, e.g.
    ``/demo/``) itself: its braces are counted, so a nested block ends where
    its own ``}`` is and is left out. Braces in quoted strings and comments
    don't count."""
    start = re.search(
        rf"^\s*location\s+{re.escape(location)}\s*\{{", conf, re.MULTILINE
    )
    if not start:
        raise LookupError(f"no location {location} in the nginx config")
    own, depth, quote, comment = [], 1, None, False
    for char in conf[start.end() :]:
        if comment:
            comment = char != "\n"
        elif quote:
            quote = None if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char == "#":
            comment = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return "".join(own)
            continue
        if depth == 1 and not comment:
            own.append(char)
    raise LookupError(f"location {location} in the nginx config is not closed")


def script_src_hashes(conf, location):
    """The ``'sha256-…'`` sources of ``script-src`` in the CSP header of the
    nginx ``location`` block (a prefix location, e.g. ``/demo/``)."""
    header = re.search(
        r'add_header\s+Content-Security-Policy\s+"([^"]*)"',
        location_block(conf, location),
    )
    if not header:
        raise LookupError(f"no Content-Security-Policy in location {location}")
    for directive in header.group(1).split(";"):
        name, *sources = directive.split()
        if name == "script-src":
            return [source for source in sources if source.startswith("'sha256-")]
    return []


class DemoCspTests(unittest.TestCase):
    def test_the_demo_csp_allows_exactly_the_demos_inline_scripts(self):
        page = inline_script_hashes(DEMO_PAGE.read_text(encoding="utf-8"))
        allowed = script_src_hashes(NGINX_CONF.read_text(encoding="utf-8"), "/demo/")
        self.assertTrue(page, "demo/index.html has its import map inline")
        self.assertEqual(
            sorted(allowed),
            sorted(page),
            "website/nginx/default.conf, location /demo/: script-src needs "
            + " ".join(page),
        )

    def test_a_changed_import_map_has_another_hash(self):
        html = DEMO_PAGE.read_text(encoding="utf-8")
        changed = html.replace('"imports"', '"imports" ', 1)
        self.assertNotEqual(html, changed)
        self.assertNotEqual(inline_script_hashes(changed), inline_script_hashes(html))

    def test_the_hash_is_the_browsers(self):
        # The CSP 3 example: "alert('Hello, world.');" hashes to this source.
        html = "<script>alert('Hello, world.');</script><script src=x.js></script>"
        self.assertEqual(
            inline_script_hashes(html),
            ["'sha256-qznLcsROx4GACP2dm0UCKCzCG+HiZ1guq6ZZDob/Tng='"],
        )

    def test_a_missing_location_or_header_is_an_error(self):
        with self.assertRaises(LookupError):
            script_src_hashes("server {}", "/demo/")
        with self.assertRaises(LookupError):
            script_src_hashes("location /demo/ {\n  root x;\n}\n", "/demo/")
        with self.assertRaises(LookupError):
            script_src_hashes("location /demo/ {\n  root x;\n", "/demo/")

    def test_a_nested_location_neither_cuts_the_block_nor_lends_its_header(self):
        conf = """
server {
    location /demo/ {
        location ~ \\.wasm$ {
            add_header Content-Security-Policy "script-src 'sha256-nested='";
        }
        # a comment with a brace }
        add_header X-Note "a brace } in a string";
        add_header Content-Security-Policy "default-src 'self'; script-src 'self' 'sha256-demo='";
    }
    location /other/ {
        add_header Content-Security-Policy "script-src 'sha256-other='";
    }
}
"""
        self.assertEqual(script_src_hashes(conf, "/demo/"), ["'sha256-demo='"])
        self.assertEqual(script_src_hashes(conf, "/other/"), ["'sha256-other='"])


if __name__ == "__main__":
    unittest.main()
