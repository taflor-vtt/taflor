"""The tutorial "Your first plugin" (docs/extending/first-plugin.md) as a test (SPEC §13.1):
its shell blocks run as written, against the finished example in
docs/examples/plugins/sea-patterns/, with the real ``plugin`` command and the game's real lock.

The zip block runs in bash and needs ``zip``. A checkout without it skips that step, and CI
(``CI`` set) fails instead, so the test can't pass there without running it.
"""

import io
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.template.loader import render_to_string
from django.test import TestCase, override_settings

from taflor_server import locks
from taflor_server.installs import services
from taflor_server.installs.services import OPERATOR
from taflor_server.testing.fixtures import make_game
from taflor_server.tests.test_installs_services import standalone

ROOT = Path(__file__).resolve().parents[4]
PAGE = ROOT / "docs" / "extending" / "first-plugin.md"
EXAMPLE = ROOT / "docs" / "examples" / "plugins" / "sea-patterns"
BLOCK = re.compile(r"^```sh\n(.*?)^```", re.MULTILINE | re.DOTALL)


def shell_blocks():
    """The page's ``sh`` blocks, in order, each as its lines."""
    return [block.strip().splitlines() for block in BLOCK.findall(PAGE.read_text())]


@override_settings(TABLE_PLUGINS=standalone())
class FirstPluginTutorialTests(TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.enterContext(override_settings(TABLE_DATA_DIR=str(self.work / "data")))
        # The reader's folder: the finished example, its tests included.
        self.folder = self.work / "sea-patterns"
        shutil.copytree(EXAMPLE, self.folder)
        self.game = make_game()
        blocks = shell_blocks()
        self.assertEqual(
            len(blocks),
            4,
            f"{PAGE.name} has {len(blocks)} sh blocks: this test runs four, in order "
            "(zip, install, link, move)",
        )
        self.zip_block, self.install_block, self.link_block, self.move_block = blocks

    def run_zip(self):
        """The page's zip block, as written, in the folder above the plugin."""
        if shutil.which("zip") is None:
            if os.environ.get("CI"):
                self.fail("CI needs zip for the tutorial's zip block")
            self.skipTest("zip isn't installed")
        archive = self.work / "sea-patterns.zip"
        archive.unlink(missing_ok=True)
        subprocess.run(
            ["bash", "-euc", "\n".join(self.zip_block)],
            cwd=self.work,
            check=True,
            capture_output=True,
        )
        return archive

    def taflor(self, line, **values):
        """One ``taflor plugin …`` line of the page, with its placeholders filled in. Returns
        what it printed."""
        for placeholder, value in values.items():
            line = line.replace(placeholder, value)
        command, name, *args = shlex.split(line)
        self.assertEqual((command, name), ("taflor", "plugin"), line)
        out = io.StringIO()
        with mock.patch("builtins.input", return_value="y"):
            stdin = io.StringIO()
            stdin.isatty = lambda: True
            with mock.patch("sys.stdin", stdin):
                call_command("plugin", *args, stdout=out, stderr=io.StringIO())
        return out.getvalue()

    def pinned(self):
        """The version of sea-patterns the game's lock pins, read afresh."""
        self.game.refresh_from_db()
        return locks.stored(self.game)["pins"].get("sea-patterns")

    def install_and_enable(self):
        archive = self.run_zip()
        install, enable = self.install_block
        out = self.taflor(
            install, **{"sea-patterns.zip": str(archive), "<game key>": self.game.key}
        )
        self.taflor(enable, **{"<game key>": self.game.key})
        return archive, out

    def test_the_zip_leaves_the_tests_out(self):
        archive = self.run_zip()
        with zipfile.ZipFile(archive) as packed:
            names = packed.namelist()
        self.assertIn("sea-patterns/table-plugin.json", names)
        self.assertIn("sea-patterns/tiles/dots.svg", names)
        self.assertFalse([name for name in names if "/tests/" in name], names)

    def test_install_and_enable_as_the_page_says(self):
        _archive, out = self.install_and_enable()
        # "The review shows the tier T0 content and, under Contributes, clothPatterns with
        # the two names."
        self.assertIn("sea-patterns 1.0.0 (content, T0)", out)
        self.assertIn("into the game", out)
        self.assertIn("contributes: clothPatterns: waves, dots", out)
        self.assertEqual(self.pinned(), "1.0.0")

    def test_the_web_review_lists_the_two_names(self):
        archive = self.run_zip()
        staged = services.install(
            {"type": "zip", "upload": archive.read_bytes(), "filename": archive.name},
            actor=OPERATOR,
            game=self.game,
        )
        self.addCleanup(services.discard, staged)
        review = services.review(staged)
        self.assertEqual(review["tier"], "content")
        self.assertEqual(review["contributes"], {"clothPatterns": ["waves", "dots"]})
        html = render_to_string(
            "taflor_manage/plugins/_review.html", {"review": review}
        )
        self.assertIn("clothPatterns: <code>waves</code>, <code>dots</code>", html)

    def test_versions_as_the_page_says(self):
        archive, _out = self.install_and_enable()
        install = self.install_block[0]
        values = {"sea-patterns.zip": str(archive), "<game key>": self.game.key}
        # "Taflor refuses a second sea-patterns 1.0.0 that differs from the first."
        tile = self.folder / "tiles" / "dots.svg"
        tile.write_text(tile.read_text().replace("</svg>", "<!-- changed --></svg>"))
        self.run_zip()
        with self.assertRaises(CommandError) as refused:
            self.taflor(install, **values)
        self.assertIn("1.0.0", str(refused.exception))
        # "Raise version, pack the zip again and install it. The game keeps the old version
        # until its game master moves it to the new one."
        manifest = self.folder / "table-plugin.json"
        manifest.write_text(manifest.read_text().replace('"1.0.0"', '"1.1.0"'))
        self.run_zip()
        self.assertIn("Installed sea-patterns 1.1.0.", self.taflor(install, **values))
        self.assertEqual(self.pinned(), "1.0.0")

    def test_the_dev_link_moves_the_game_to_the_folder(self):
        self.install_and_enable()
        (link,) = self.link_block
        # "On an instance that runs with DEBUG".
        with override_settings(DEBUG=True):
            out = self.taflor(link, **{"/path/to/sea-patterns": str(self.folder)})
            version = re.search(r"Linked sea-patterns (\S+) to", out).group(1)
            self.assertTrue(version.startswith("0.0.0-dev+"), out)
            # Linking alone leaves the game on its own 1.0.0.
            self.assertEqual(self.pinned(), "1.0.0")
            for line in self.move_block:
                self.taflor(line, **{"<version>": version, "<game key>": self.game.key})
            self.assertEqual(self.pinned(), version)
            # "After a change to the manifest, link it again and enable the new version the
            # same way." The version comes from the files' newest modification time.
            manifest = self.folder / "table-plugin.json"
            manifest.write_text(manifest.read_text().replace("Two cloth", "2 cloth"))
            later = int(version.rpartition("+")[2]) + 60
            os.utime(manifest, (later, later))
            out = self.taflor(link, **{"/path/to/sea-patterns": str(self.folder)})
            newer = re.search(r"Linked sea-patterns (\S+) to", out).group(1)
            self.assertNotEqual(newer, version)
            for line in self.move_block:
                self.taflor(line, **{"<version>": newer, "<game key>": self.game.key})
            self.assertEqual(self.pinned(), newer)
