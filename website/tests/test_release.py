"""The latest release on the product pages and the changelog in the docs come from CHANGELOG.md.

``build_pages.py --changelog`` fills the product pages' release markers, and ``docs_hooks.py``
generates the docs page ``changelog.md``. Standard library only, like the other website tests.
"""

import importlib.util
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WEBSITE = Path(__file__).resolve().parents[1]
ROOT = WEBSITE.parent
CHANGELOG = ROOT / "CHANGELOG.md"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_pages = load("build_pages", WEBSITE / "build_pages.py")
docs_hooks = load("docs_hooks", WEBSITE / "docs_hooks.py")

#: The newest release heading of the real changelog, read independently of both scripts.
NEWEST = re.search(
    r"^## (\S+) \((\S+)\)$", CHANGELOG.read_text(encoding="utf-8"), re.MULTILINE
).groups()


class ProductPageReleaseTests(unittest.TestCase):
    def test_latest_release_is_the_newest_heading(self):
        version, iso, day, month = build_pages.latest_release(CHANGELOG)
        self.assertEqual((version, iso), NEWEST)
        self.assertEqual(iso, f"{iso[:4]}-{month:02d}-{day:02d}")

    def test_markers_are_filled_in_the_page_language(self):
        release = ("0.3.0", "2026-12-06", 6, 12)
        page = (
            '<html lang="{}"><p><!-- release: version --> of <!-- release: date --></p>'
        )
        self.assertEqual(
            build_pages.fill_release(page.format("en"), release, Path("x")),
            '<html lang="en"><p>0.3.0 of <time datetime="2026-12-06">6 December 2026</time></p>',
        )
        self.assertEqual(
            build_pages.fill_release(page.format("de"), release, Path("x")),
            '<html lang="de"><p>0.3.0 of <time datetime="2026-12-06">6. Dezember 2026</time></p>',
        )

    def test_a_page_without_markers_needs_no_changelog(self):
        self.assertEqual(
            build_pages.fill_release("<p>x</p>", None, Path("x")), "<p>x</p>"
        )

    def test_markers_without_changelog_stop_the_build(self):
        with self.assertRaises(SystemExit):
            build_pages.fill_release("<!-- release: version -->", None, Path("x"))

    def test_the_product_pages_show_the_newest_release(self):
        with tempfile.TemporaryDirectory() as out:
            subprocess.run(
                [
                    sys.executable,
                    WEBSITE / "build_pages.py",
                    WEBSITE / "src",
                    out,
                    "--changelog",
                    CHANGELOG,
                    # The plugins pages name the API versions (test_plugins_page.py).
                    "--protocol-js",
                    WEBSITE.parent / "protocol" / "version.js",
                    "--extensions-py",
                    WEBSITE.parent / "server" / "taflor_server" / "extensions.py",
                ],
                check=True,
            )
            for page in ("index.html", "de/index.html"):
                html = (Path(out) / page).read_text(encoding="utf-8")
                with self.subTest(page=page):
                    self.assertNotIn("<!-- release:", html)
                    self.assertIn(
                        f"{NEWEST[0]} vo"
                        if page.startswith("de")
                        else f"{NEWEST[0]}, released on",
                        html,
                    )
                    self.assertIn(f'<time datetime="{NEWEST[1]}">', html)


class ChangelogPageTests(unittest.TestCase):
    def test_the_notes_start_with_the_newest_release(self):
        notes = docs_hooks.release_notes()
        self.assertTrue(notes.startswith(f"## {NEWEST[0]} ({NEWEST[1]})"), notes[:80])
        self.assertNotIn("towncrier", notes)

    def test_every_release_is_on_the_page(self):
        text = CHANGELOG.read_text(encoding="utf-8")
        notes = docs_hooks.release_notes()
        for heading in re.findall(r"^## \d+\.\d+\.\d+ .*$", text, re.MULTILINE):
            with self.subTest(heading=heading):
                self.assertIn(heading, notes)

    def test_latest_release_heading(self):
        self.assertEqual(
            docs_hooks.latest_release_heading(), f"{NEWEST[0]} ({NEWEST[1]})"
        )

    def test_the_docs_page_has_both_markers(self):
        page = (ROOT / "docs" / "changelog.md").read_text(encoding="utf-8")
        self.assertIn("<!-- generated: changelog -->", page)
        self.assertIn("<!-- generated: latest-release -->", page)


if __name__ == "__main__":
    unittest.main()
