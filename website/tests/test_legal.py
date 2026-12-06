"""The legal pages get the operator's address and phone number only when the container starts.

The repository and the image hold placeholders, and website/nginx/legal.sh fills them in from
the environment (website/deploy/deployment.yml). Standard library only, like the other website
tests.
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

WEBSITE = Path(__file__).resolve().parents[1]
SCRIPT = WEBSITE / "nginx" / "legal.sh"
PAGES = ("impressum", "imprint", "datenschutz", "privacy")
PLACEHOLDERS = (
    "${TAFLOR_LEGAL_STREET}",
    "${TAFLOR_LEGAL_PLACE}",
    "${TAFLOR_LEGAL_PHONE}",
)
VALUES = {
    "TAFLOR_LEGAL_STREET": "Musterweg 1",
    "TAFLOR_LEGAL_PLACE": "12345 Musterstadt",
    "TAFLOR_LEGAL_PHONE": "0123 456789",
}


class LegalPagesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        for page in PAGES:
            (self.root / page).mkdir()
            shutil.copy(
                WEBSITE / "src" / page / "index.html", self.root / page / "index.html"
            )

    def run_script(self, values):
        env = {"PATH": os.environ["PATH"], "TAFLOR_HTML_ROOT": str(self.root), **values}
        return subprocess.run(
            ["sh", str(SCRIPT)], env=env, capture_output=True, text=True
        )

    def text(self, page):
        return (self.root / page / "index.html").read_text(encoding="utf-8")

    def test_the_pages_hold_placeholders_and_no_phone_number(self):
        for page in PAGES:
            text = self.text(page)
            for placeholder in PLACEHOLDERS:
                self.assertIn(placeholder, text, page)
            self.assertIsNone(re.search(r"\b0\d{3}[ /]?\d{5,}", text), page)

    def test_the_script_fills_in_every_page(self):
        result = self.run_script(VALUES)
        self.assertEqual(result.returncode, 0, result.stderr)
        for page in PAGES:
            text = self.text(page)
            self.assertNotIn("${TAFLOR_LEGAL_", text, page)
            for value in VALUES.values():
                self.assertIn(value, text, page)
        self.assertIn(
            "Musterweg 1<br>\n        12345 Musterstadt<br>", self.text("impressum")
        )

    def test_values_are_escaped(self):
        values = {**VALUES, "TAFLOR_LEGAL_STREET": "A & B <i>|\\ 2"}
        result = self.run_script(values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("A &amp; B &lt;i&gt;|\\ 2", self.text("imprint"))

    def test_a_missing_value_stops_the_container(self):
        values = {**VALUES, "TAFLOR_LEGAL_PHONE": ""}
        result = self.run_script(values)
        self.assertEqual(result.returncode, 1)
        self.assertIn("TAFLOR_LEGAL_PHONE is not set", result.stderr)
        self.assertIn("${TAFLOR_LEGAL_STREET}", self.text("imprint"))


if __name__ == "__main__":
    unittest.main()
