"""``scripts/docs_pins.py``: the docs' install pins, found, checked and set (M3-20)."""

import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "docs_pins.py"
spec = importlib.util.spec_from_file_location("docs_pins", SCRIPT)
docs_pins = importlib.util.module_from_spec(spec)
sys.modules["docs_pins"] = docs_pins
spec.loader.exec_module(docs_pins)

PAGE = """\
    curl -fsSLO https://lorebase.eu/taflor/taflor/raw/tag/0.11.0/compose.yaml
    TAFLOR_VERSION=0.11.0
    image: lorebase.eu/sven/taflor:0.11.0
pip install "taflor-server[redis]==0.11.0"
| `TAFLOR_VERSION` | the image tag: a release such as `0.11.0`, or `latest` |
Since 0.9.0 the server keeps it. taflor-protocol==0.11.0 is no pin of ours.
"""


class DocsPinsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="taflor-pins-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        docs = self.root / "docs"
        (docs / "hosting").mkdir(parents=True)
        self.page = docs / "hosting" / "docker.md"
        self.page.write_text(PAGE, encoding="utf-8")
        self.upgrade = docs / "hosting" / "upgrading.md"
        self.upgrade.write_text(
            'pip install "taflor-server==0.11.0"\n', encoding="utf-8"
        )
        changelog = docs / "changelog.md"
        changelog.write_text("## 0.10.0\nTAFLOR_VERSION=0.10.0\n", encoding="utf-8")
        for name, value in (
            ("ROOT", self.root),
            ("DOCS", docs),
            ("SKIPPED", {changelog}),
        ):
            original = getattr(docs_pins, name)
            setattr(docs_pins, name, value)
            self.addCleanup(setattr, docs_pins, name, original)

    def test_every_kind_is_found_and_they_agree(self):
        kinds = sorted({name for _path, name, _v in docs_pins.found()})
        self.assertEqual(kinds, sorted(docs_pins.PINS))
        self.assertEqual(docs_pins.problems(), [])

    def test_set_writes_every_pin_and_nothing_else(self):
        changed = docs_pins.set_version("0.12.0")
        self.assertEqual(sorted(changed), sorted([self.page, self.upgrade]))
        text = self.page.read_text(encoding="utf-8")
        self.assertEqual(
            text,
            PAGE.replace("0.11.0", "0.12.0").replace(
                "taflor-protocol==0.12.0", "taflor-protocol==0.11.0"
            ),
        )
        self.assertIn("Since 0.9.0", text)
        self.assertIn("0.12.0", self.upgrade.read_text(encoding="utf-8"))
        self.assertIn(
            "TAFLOR_VERSION=0.10.0",
            (self.root / "docs" / "changelog.md").read_text(encoding="utf-8"),
        )
        self.assertEqual({v for _p, _n, v in docs_pins.found()}, {"0.12.0"})
        with self.assertRaises(SystemExit):
            docs_pins.set_version("0.12.0.dev0")

    def test_disagreeing_or_missing_pins_are_named(self):
        self.upgrade.write_text('pip install "taflor-server==0.11.1"\n')
        (error,) = docs_pins.problems()
        self.assertIn("disagree", error)
        self.assertIn("docs/hosting/upgrading.md (package) 0.11.1", error)
        self.page.write_text("no pins here\n")
        self.upgrade.write_text("none\n")
        self.assertEqual(len(docs_pins.problems()), len(docs_pins.PINS))


if __name__ == "__main__":
    unittest.main()
